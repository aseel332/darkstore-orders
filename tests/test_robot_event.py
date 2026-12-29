"""What robots say can arrive twice, late or in the wrong order."""

import pytest

from handlers import robot_event
from store import config, robots
from store.errors import RecordBusy
from store.orders import get_order


@pytest.fixture
def say():
    def event(robot_id, kind, order_id=None):
        order = {"orderId": order_id} if order_id else {}
        robot_event.handler({"robotId": robot_id, "type": kind, **order}, None)

    return event


@pytest.fixture
def working(add_order, add_robot):
    """Robot 1 was given order 1."""
    add_order("ord-1")
    add_robot("robot-1")
    robots.assign_robot(get_order("ord-1"))


def test_a_new_robot_adds_itself(say):
    say("robot-7", "online")
    assert robots.idle_robots() == ["robot-7"]


def test_a_robot_that_leaves_gets_no_orders(say, robot):
    say("robot-7", "online")
    say("robot-7", "offline")
    assert robots.idle_robots() == []
    say("robot-7", "online")
    assert robots.idle_robots() == ["robot-7"]


def test_an_order_is_picked_and_delivered(say, working, robot):
    say("robot-1", "accepted", "ord-1")
    assert get_order("ord-1")["status"] == "PICKING"
    say("robot-1", "delivered", "ord-1")
    order = get_order("ord-1")
    assert order["status"] == "COMPLETED"
    assert order["completedAt"] >= order["acceptedAt"]
    assert robot("robot-1") == {"robotId": "robot-1", "status": "IDLE"}


def test_delivered_can_arrive_before_accepted(say, working):
    say("robot-1", "delivered", "ord-1")
    say("robot-1", "accepted", "ord-1")
    assert get_order("ord-1")["status"] == "COMPLETED"


def test_an_old_delivery_does_not_free_a_robot_that_moved_on(say, working, add_order, robot):
    say("robot-1", "delivered", "ord-1")
    add_order("ord-2")
    robots.assign_robot(get_order("ord-2"))
    say("robot-1", "delivered", "ord-1")
    assert robot("robot-1") == {"robotId": "robot-1", "status": "BUSY", "orderId": "ord-2"}


def test_a_robot_cannot_touch_the_order_of_another(say, working, add_robot, robot):
    add_robot("robot-2")
    say("robot-2", "accepted", "ord-1")
    say("robot-2", "delivered", "ord-1")
    assert get_order("ord-1")["status"] == "ASSIGNED"
    assert robot("robot-1")["status"] == "BUSY"


def test_a_busy_robot_stays_busy_whatever_it_says_about_itself(say, working, robot):
    say("robot-1", "online")
    say("robot-1", "offline")
    assert robot("robot-1") == {"robotId": "robot-1", "status": "BUSY", "orderId": "ord-1"}


def test_an_event_about_a_missing_order_creates_nothing(say, add_robot):
    add_robot("robot-1")
    say("robot-1", "accepted", "ord-9")
    say("robot-1", "delivered", "ord-9")
    assert get_order("ord-9") is None


def test_an_unknown_event_is_an_error():
    with pytest.raises(ValueError):
        robot_event.handler({"robotId": "robot-1", "type": "dancing"}, None)


def test_tries_again_when_the_record_is_busy(monkeypatch):
    monkeypatch.setattr(robot_event.time, "sleep", lambda seconds: None)
    answers = iter([RecordBusy(), RecordBusy(), True])

    def change():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert robot_event.try_again_if_busy(change) is True


def test_gives_up_when_the_record_stays_busy(monkeypatch):
    monkeypatch.setattr(robot_event.time, "sleep", lambda seconds: None)

    def change():
        raise RecordBusy

    with pytest.raises(RecordBusy):
        robot_event.try_again_if_busy(change)


def test_ignored_events_are_counted(say, working, capsys):
    say("robot-1", "accepted", "ord-1")
    assert "EventsIgnored" not in capsys.readouterr().out
    say("robot-1", "accepted", "ord-1")
    assert "EventsIgnored" in capsys.readouterr().out


def test_deliveries_never_lose_half_of_the_change(working, robot):
    # The robot's record says it works on something else, which should be impossible.
    config.dynamodb().put_item(
        TableName="robots", Item={"robotId": "robot-1", "status": "BUSY", "orderId": "ord-5"}
    )
    with pytest.raises(RuntimeError):
        robots.deliver_order("ord-1", "robot-1")
    assert get_order("ord-1")["status"] == "ASSIGNED"
