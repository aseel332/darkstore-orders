"""What robots say can arrive twice, late or in the wrong order."""

import pytest

from handlers import robot_event
from store import config, robots
from store.errors import RecordBusy
from store.orders import get_order

OLD, NOW, NEW = 1, 2, 3  # sessions: a higher one connected later


@pytest.fixture
def say():
    def event(robot_id, kind, order_id=None, trip=1, session=NOW):
        order = {"orderId": order_id, "trip": trip} if order_id else {}
        said = {"robotId": robot_id, "type": kind, "sessionId": session, **order}
        robot_event.handler(said, None)

    return event


@pytest.fixture
def state(robot):
    """A robot's status, order and trip."""

    def read(robot_id):
        found = robot(robot_id)
        return found["status"], found.get("orderId"), found.get("trip")

    return read


@pytest.fixture
def give():
    """Give an order to whichever robot is free."""
    return lambda order_id: robots.assign_robot(get_order(order_id))


@pytest.fixture
def working(say, add_order, give):
    """Robot 1 was given order 1."""
    add_order("ord-1")
    say("robot-1", "online")
    give("ord-1")


# ---------- When all goes well ----------


def test_a_new_robot_adds_itself(say):
    say("robot-7", "online")
    assert robots.idle_robots() == ["robot-7"]


def test_a_robot_that_leaves_gets_no_orders(say):
    say("robot-7", "online")
    say("robot-7", "offline")
    assert robots.idle_robots() == []
    say("robot-7", "online", session=NEW)
    assert robots.idle_robots() == ["robot-7"]


def test_an_order_is_picked_and_delivered(say, working, state):
    say("robot-1", "accepted", "ord-1")
    assert get_order("ord-1")["status"] == "PICKING"
    say("robot-1", "delivered", "ord-1")
    order = get_order("ord-1")
    assert order["status"] == "COMPLETED"
    assert order["completedAt"] >= order["acceptedAt"]
    assert state("robot-1") == ("IDLE", None, None)


# ---------- Twice, or in the wrong order ----------


def test_delivered_can_arrive_before_accepted(say, working):
    say("robot-1", "delivered", "ord-1")
    say("robot-1", "accepted", "ord-1")
    assert get_order("ord-1")["status"] == "COMPLETED"


def test_an_old_delivery_does_not_free_a_robot_that_moved_on(say, working, add_order, give, state):
    say("robot-1", "delivered", "ord-1")
    add_order("ord-2")
    give("ord-2")
    say("robot-1", "delivered", "ord-1")
    assert state("robot-1") == ("BUSY", "ord-2", 1)


def test_a_robot_cannot_touch_the_order_of_another(say, working, state):
    say("robot-2", "online")
    say("robot-2", "accepted", "ord-1")
    say("robot-2", "delivered", "ord-1")
    assert get_order("ord-1")["status"] == "ASSIGNED"
    assert state("robot-1") == ("BUSY", "ord-1", 1)


def test_a_hello_from_just_before_the_job_changes_nothing(say, working, state):
    say("robot-1", "online")
    assert state("robot-1") == ("BUSY", "ord-1", 1)


def test_a_busy_robot_cannot_leave(say, working, state):
    say("robot-1", "offline")
    assert state("robot-1") == ("BUSY", "ord-1", 1)


def test_an_event_about_a_missing_order_creates_nothing(say):
    say("robot-1", "online")
    say("robot-1", "accepted", "ord-9")
    say("robot-1", "delivered", "ord-9")
    assert get_order("ord-9") is None


# ---------- When a robot fails ----------


def test_a_crash_gives_the_order_to_another_robot(say, working, give, state):
    say("robot-1", "accepted", "ord-1")
    say("robot-2", "online")
    say("robot-1", "lost")
    assert state("robot-1") == ("OFFLINE", None, None)
    order = get_order("ord-1")
    assert (order["status"], order["trip"]) == ("PLACED", 1)
    assert "robotId" not in order
    assert "releasedAt" in order

    assert give("ord-1") == "robot-2"
    assert get_order("ord-1")["trip"] == 2


def test_a_robot_back_from_the_dead_is_refused(say, working, give, state):
    say("robot-2", "online")
    say("robot-1", "lost")
    give("ord-1")
    say("robot-1", "delivered", "ord-1", trip=1)
    assert get_order("ord-1")["status"] == "ASSIGNED"
    assert state("robot-2") == ("BUSY", "ord-1", 2)


def test_an_old_trip_is_refused_even_from_the_right_robot(say, working, give, state):
    say("robot-1", "lost")
    say("robot-1", "online", session=NEW)
    give("ord-1")  # the same robot gets the same order again
    say("robot-1", "accepted", "ord-1", trip=1)
    say("robot-1", "delivered", "ord-1", trip=1)
    assert get_order("ord-1")["status"] == "ASSIGNED"
    say("robot-1", "delivered", "ord-1", trip=2)
    assert get_order("ord-1")["status"] == "COMPLETED"


def test_a_crash_without_an_order_only_switches_the_robot_off(say, state):
    say("robot-1", "online")
    say("robot-1", "lost")
    assert state("robot-1") == ("OFFLINE", None, None)


def test_an_order_is_taken_back_only_once(say, working, capsys):
    say("robot-1", "lost")
    say("robot-1", "lost")
    assert capsys.readouterr().out.count('"OrdersRescued": 1') == 1
    assert get_order("ord-1")["status"] == "PLACED"


def test_a_late_goodbye_from_an_old_connection_is_ignored(say, state):
    say("robot-1", "online", session=OLD)
    say("robot-1", "online", session=NEW)
    say("robot-1", "lost", session=OLD)
    say("robot-1", "offline", session=OLD)
    assert state("robot-1") == ("IDLE", None, None)


def test_a_robot_that_only_lost_its_connection_keeps_its_order(say, working, robot, state):
    say("robot-1", "online", "ord-1", session=NEW)
    say("robot-1", "lost", session=NOW)
    assert state("robot-1") == ("BUSY", "ord-1", 1)
    assert robot("robot-1")["sessionId"] == NEW


def test_a_program_that_started_again_has_forgotten_its_order(say, working, state):
    say("robot-1", "online", session=NEW)
    assert get_order("ord-1")["status"] == "PLACED"
    assert state("robot-1") == ("IDLE", None, None)


def test_an_old_hello_that_arrives_late_does_not_cost_the_robot_its_order(say, working, state):
    say("robot-1", "online", session=OLD)
    assert state("robot-1") == ("BUSY", "ord-1", 1)


def test_an_old_hello_does_not_replace_a_newer_session(say, robot):
    say("robot-1", "online", session=NEW)
    say("robot-1", "online", session=OLD)
    assert robot("robot-1")["sessionId"] == NEW


def test_a_robot_we_gave_up_on_returns_by_itself(say, working, robot, state):
    robots.take_order_back(robot("robot-1"))  # the watchdog thought it was stuck
    say("robot-1", "delivered", "ord-1")
    assert get_order("ord-1")["status"] == "PLACED"
    say("robot-1", "online")
    assert state("robot-1") == ("IDLE", None, None)


def test_looks_again_if_the_robot_changed_meanwhile(say, working, robot, state, monkeypatch):
    # "Delivered" gets in between reading the robot and taking its order back.
    monkeypatch.setattr(robot_event.time, "sleep", lambda seconds: None)
    before = robot("robot-1")
    say("robot-1", "delivered", "ord-1")
    answers = iter([before])
    read = robots.read_robot
    monkeypatch.setattr(
        robots, "read_robot", lambda robot_id: next(answers, None) or read(robot_id)
    )
    say("robot-1", "lost")
    assert get_order("ord-1")["status"] == "COMPLETED"
    assert state("robot-1") == ("OFFLINE", None, None)


# ---------- Mistakes and bad luck ----------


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


def test_deliveries_never_lose_half_of_the_change(working):
    # The robot's record says it works on something else, which should be impossible.
    config.dynamodb().put_item(
        TableName="robots",
        Item={"robotId": "robot-1", "status": "BUSY", "orderId": "ord-5", "trip": 1},
    )
    with pytest.raises(RuntimeError):
        robots.deliver_order("ord-1", "robot-1", 1)
    assert get_order("ord-1")["status"] == "ASSIGNED"
