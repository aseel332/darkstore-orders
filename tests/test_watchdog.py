"""The watchdog must catch every silent robot, and leave the healthy ones alone."""

import pytest

from handlers import watchdog
from store import config, robots
from store.errors import RecordBusy
from store.orders import get_order

START = 1_000_000


@pytest.fixture
def clock(monkeypatch):
    """Time stands still until a test moves it."""

    class Clock:
        now = START

        def wait(self, seconds):
            self.now += seconds * 1000

    clock = Clock()
    monkeypatch.setattr(watchdog, "now_ms", lambda: clock.now)
    monkeypatch.setattr(robots, "now_ms", lambda: clock.now)
    return clock


@pytest.fixture
def report(clock):
    """What the rule in template.yaml writes when a robot reports its position."""

    def write(robot_id, order_id, trip=1):
        place = {"robotId": robot_id, "at": clock.now, "orderId": order_id, "trip": trip}
        config.dynamodb().put_item(TableName="positions", Item=place)

    return write


@pytest.fixture
def give(clock, add_order, add_robot):
    def order(order_id, robot_id):
        add_order(order_id)
        add_robot(robot_id)
        assert robots.assign_robot(get_order(order_id)) == robot_id

    return order


def check():
    watchdog.handler({}, None)


def test_takes_the_order_from_a_silent_robot(give, report, clock, robot):
    give("ord-1", "robot-1")
    clock.wait(20)
    report("robot-1", "ord-1")
    clock.wait(31)
    check()
    assert get_order("ord-1")["status"] == "PLACED"
    assert robot("robot-1")["status"] == "OFFLINE"


def test_leaves_a_robot_alone_that_reported_lately(give, report, clock):
    give("ord-1", "robot-1")
    clock.wait(300)
    report("robot-1", "ord-1")
    clock.wait(29)
    check()
    assert get_order("ord-1")["status"] == "ASSIGNED"


def test_a_new_job_gets_30_seconds_before_the_first_report(give, report, clock):
    report("robot-1", "ord-0")  # its last report is old, because it was waiting for work
    clock.wait(600)
    give("ord-1", "robot-1")
    clock.wait(29)
    check()
    assert get_order("ord-1")["status"] == "ASSIGNED"
    clock.wait(2)
    check()
    assert get_order("ord-1")["status"] == "PLACED"


@pytest.mark.parametrize(("order_id", "trip"), [("ord-0", 1), ("ord-1", 0)])
def test_reports_about_another_trip_do_not_count(give, report, clock, order_id, trip):
    give("ord-1", "robot-1")
    clock.wait(31)
    report("robot-1", order_id, trip)
    check()
    assert get_order("ord-1")["status"] == "PLACED"


def test_ignores_robots_without_an_order(add_robot, clock, robot):
    add_robot("robot-1")
    clock.wait(600)
    check()
    assert robot("robot-1")["status"] == "IDLE"


def test_a_trip_that_just_ended_is_left_alone(give, clock, monkeypatch, robot):
    # The robot delivers after the watchdog has read the list.
    give("ord-1", "robot-1")
    clock.wait(31)
    silent = watchdog.silent_robots()
    robots.deliver_order("ord-1", "robot-1", 1)
    monkeypatch.setattr(watchdog, "silent_robots", lambda: silent)
    check()
    assert get_order("ord-1")["status"] == "COMPLETED"
    assert robot("robot-1")["status"] == "IDLE"


def test_one_problem_does_not_stop_the_other_rescues(give, clock, monkeypatch, capsys):
    give("ord-1", "robot-1")
    give("ord-2", "robot-2")
    give("ord-3", "robot-3")
    clock.wait(31)
    take_back = robots.take_order_back

    def sometimes(robot):
        if robot["robotId"] == "robot-1":
            raise ValueError
        if robot["robotId"] == "robot-2":
            raise RecordBusy
        return take_back(robot)

    monkeypatch.setattr(watchdog, "take_order_back", sometimes)
    with pytest.raises(RuntimeError, match="robot-1"):
        check()
    assert get_order("ord-3")["status"] == "PLACED"
    assert "SilentRobots" not in capsys.readouterr().out  # so the alarm goes off


def test_says_that_it_looked_even_if_all_is_well(clock, capsys):
    check()
    assert '"SilentRobots": 0' in capsys.readouterr().out
