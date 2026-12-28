"""The worker: one robot per order, whatever SQS does."""

import json

from handlers import assign_robot, complete_order, get_order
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
    assert robot("robot-1") == {"robotId": "robot-1", "status": "BUSY", "orderId": "ord-1"}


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


def test_a_robot_that_was_just_taken_is_skipped(add_order, add_robot, robot, monkeypatch):
    add_order("ord-1")
    add_robot("robot-1", status="BUSY")
    add_robot("robot-2")
    monkeypatch.setattr(robots, "idle_robots", lambda: ["robot-1", "robot-2"])
    deliver({"orderId": "ord-1"})
    assert read_order("ord-1")["robotId"] == "robot-2"


def test_waits_in_the_queue_when_every_robot_is_busy(add_order, add_robot, queued, monkeypatch):
    monkeypatch.setattr(assign_robot, "WAIT_SECONDS", 0)
    add_order("ord-1")
    add_robot("robot-1", status="BUSY")
    assert deliver({"orderId": "ord-1"}) == []
    assert queued() == [{"orderId": "ord-1", "waits": 1}]


def test_stops_waiting_after_the_limit(add_order, queued):
    add_order("ord-1")
    assert deliver({"orderId": "ord-1", "waits": assign_robot.MAX_WAITS}) == ["m0"]
    assert queued() == []


def test_one_bad_message_does_not_stop_the_others(add_order, add_robot):
    add_order("ord-1")
    add_robot("robot-1")
    assert deliver({"orderId": "missing"}, {"orderId": "ord-1"}) == ["m0"]
    assert read_order("ord-1")["status"] == "ASSIGNED"


def test_completing_an_order_frees_the_robot_once(add_order, add_robot, robot):
    add_order("ord-1")
    add_robot("robot-1")
    deliver({"orderId": "ord-1"})
    assert complete_order.handler(path("ord-1"), None)["statusCode"] == 200
    assert robot("robot-1") == {"robotId": "robot-1", "status": "IDLE"}

    # The robot moves on to order 2. Completing order 1 again must not free it.
    add_order("ord-2")
    deliver({"orderId": "ord-2"})
    assert complete_order.handler(path("ord-1"), None)["statusCode"] == 200
    assert robot("robot-1")["orderId"] == "ord-2"


def test_cannot_complete_an_order_without_a_robot(add_order):
    add_order("ord-1")
    assert complete_order.handler(path("ord-1"), None)["statusCode"] == 409
    assert complete_order.handler(path("missing"), None)["statusCode"] == 404


def test_reads_an_order_back(add_order):
    add_order("ord-1")
    response = get_order.handler(path("ord-1"), None)
    assert json.loads(response["body"]) == {"orderId": "ord-1", "status": "PLACED", "placedAt": 1}
    assert get_order.handler(path("missing"), None)["statusCode"] == 404
