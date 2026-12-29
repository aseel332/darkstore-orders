"""The worker: one robot per order, whatever SQS does."""

import json

from handlers import assign_robot, get_order
from store import robots
from store.orders import get_order as read_order


def deliver(*messages):
    records = [{"messageId": f"m{n}", "body": json.dumps(m)} for n, m in enumerate(messages)]
    failures = assign_robot.handler({"Records": records}, None)["batchItemFailures"]
    return [failure["itemIdentifier"] for failure in failures]


def path(order_id):
    return {"pathParameters": {"orderId": order_id}}


def test_gives_an_order_a_robot(add_order, add_robot, robot):
    add_order("ord-1")
    add_robot("robot-1")
    assert deliver({"orderId": "ord-1"}) == []
    assert read_order("ord-1")["status"] == "ASSIGNED"
    assert read_order("ord-1")["robotId"] == "robot-1"
    assert read_order("ord-1")["trip"] == 1
    busy = robot("robot-1")
    assert (busy["status"], busy["orderId"], busy["trip"]) == ("BUSY", "ord-1", 1)


def test_plans_the_route_when_it_assigns_the_robot(add_order, add_robot):
    near, far = "L0-A1-009-01-A", "L0-A1-001-02-A"
    add_order("ord-1", items=[{"location": far}, {"location": near}])
    add_robot("robot-1")
    deliver({"orderId": "ord-1"})
    assert read_order("ord-1")["stops"] == [near, far]


def test_the_same_message_twice_uses_one_robot(add_order, add_robot):
    add_order("ord-1")
    add_robot("robot-1")
    add_robot("robot-2")
    assert deliver({"orderId": "ord-1"}, {"orderId": "ord-1"}) == []
    assert len(robots.idle_robots()) == 1


def test_two_workers_with_the_same_message_use_one_robot(add_order, add_robot, robot, monkeypatch):
    # The second worker read the order while it was still PLACED, so only the
    # database condition can stop it.
    add_order("ord-1")
    add_robot("robot-1")
    add_robot("robot-2")
    before = read_order("ord-1")
    deliver({"orderId": "ord-1"})
    monkeypatch.setattr(assign_robot, "get_order", lambda order_id: before)
    assert deliver({"orderId": "ord-1"}) == []
    assert len(robots.idle_robots()) == 1


def test_a_slow_worker_cannot_reuse_the_number_of_a_failed_trip(
    add_order, add_robot, robot, monkeypatch
):
    # It read the order before trip 1. Since then trip 1 started, failed and was taken back.
    add_order("ord-1")
    add_robot("robot-1")
    add_robot("robot-2")
    before = read_order("ord-1")
    deliver({"orderId": "ord-1"})
    robots.take_order_back(robot(read_order("ord-1")["robotId"]))
    monkeypatch.setattr(assign_robot, "get_order", lambda order_id: before)
    deliver({"orderId": "ord-1"})
    assert read_order("ord-1")["status"] == "PLACED"
    monkeypatch.undo()


def test_a_robot_that_was_just_taken_is_skipped(add_order, add_robot, robot, monkeypatch):
    add_order("ord-1")
    add_robot("robot-1", status="BUSY")
    add_robot("robot-2")
    monkeypatch.setattr(robots, "idle_robots", lambda: ["robot-1", "robot-2"])
    deliver({"orderId": "ord-1"})
    assert read_order("ord-1")["robotId"] == "robot-2"


def test_waits_in_the_queue_when_every_robot_is_busy(add_order, add_robot, queued, monkeypatch):
    monkeypatch.setattr(assign_robot, "FIRST_WAIT_SECONDS", 0)
    add_order("ord-1")
    add_robot("robot-1", status="BUSY")
    assert deliver({"orderId": "ord-1"}) == []
    assert queued() == [{"orderId": "ord-1", "waits": 1}]


def test_waits_10_minutes_before_aws_sees_an_endless_loop():
    waits = [assign_robot.seconds_to_wait(n) for n in range(assign_robot.MAX_WAITS)]
    assert waits == sorted(waits)
    assert 600 <= sum(waits) <= 660
    assert max(waits) <= 900  # the longest delay that SQS allows
    assert len(waits) + 1 < 16  # Lambda blocks a message that comes round about 16 times


def test_stops_waiting_after_the_limit(add_order, queued):
    add_order("ord-1")
    assert deliver({"orderId": "ord-1", "waits": assign_robot.MAX_WAITS}) == ["m0"]
    assert queued() == []


def test_one_bad_message_does_not_stop_the_others(add_order, add_robot):
    add_order("ord-1")
    add_robot("robot-1")
    assert deliver({"orderId": "missing"}, {"orderId": "ord-1"}) == ["m0"]
    assert read_order("ord-1")["status"] == "ASSIGNED"


def test_reads_an_order_back(add_order):
    add_order("ord-1")
    response = get_order.handler(path("ord-1"), None)
    assert json.loads(response["body"])["status"] == "PLACED"
    assert get_order.handler(path("missing"), None)["statusCode"] == 404
