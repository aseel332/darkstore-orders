"""The whole journey of one order, with a simulated robot and only the network left out."""

import json

import pytest
from boto3.dynamodb.types import TypeSerializer
from simulator.robot import Robot

from handlers import (
    assign_robot,
    get_order,
    place_order,
    publish_order,
    robot_event,
    send_job,
    watchdog,
)
from store import config
from store.orders import get_order as read_order


class Network:
    """Carries jobs to the robots and their events back, in place of IoT Core."""

    def __init__(self):
        self.now = 0.0
        self.robots = {}
        self.statuses = []

    def add_robot(self, robot_id):
        """Connect a simulated robot. It starts working only when a test tells it to."""
        link = Link(self, robot_id)
        robot = Robot(robot_id, link, clock=lambda: self.now, sleep=self.sleep)
        self.robots[f"store/1/robots/{robot_id}/jobs"] = robot
        robot.say_hello()
        return robot

    def publish(self, topic, qos, payload):
        self.robots[topic].receive(json.loads(payload))

    def sleep(self, seconds):
        self.now += seconds


class Link:
    def __init__(self, network, robot_id):
        self.network = network
        self.robot_id = robot_id

    def send(self, kind, **message):
        if kind == "events":
            robot_event.handler({**message, "robotId": self.robot_id, "sessionId": 1}, None)
            if "orderId" in message:
                self.network.statuses.append(read_order(message["orderId"])["status"])


@pytest.fixture
def network(monkeypatch):
    network = Network()
    monkeypatch.setattr(config, "iot", lambda: network)
    return network


def in_stream(order_id):
    """The order as DynamoDB Streams would report it."""
    order = TypeSerializer().serialize(read_order(order_id))["M"]
    change = {"Keys": {"orderId": order["orderId"]}, "NewImage": order, "SequenceNumber": "1"}
    return {"Records": [{"dynamodb": change}]}


def give_to_a_robot(order_id, queued):
    """What AWS does whenever an order becomes PLACED."""
    publish_order.handler(in_stream(order_id), None)
    [message] = queued()
    record = {"messageId": "1", "body": json.dumps(message)}
    assert assign_robot.handler({"Records": [record]}, None) == {"batchItemFailures": []}
    assert send_job.handler(in_stream(order_id), None) == {"batchItemFailures": []}


def test_one_order_from_placed_to_completed(add_product, stock_of, queued, network, robot):
    add_product("tea", stock=1)
    body = json.dumps({"items": [{"productId": "tea", "quantity": 1}]})

    def place(key):
        return place_order.handler({"headers": {"idempotency-key": key}, "body": body}, None)

    first = place("first-buyer")
    order_id = json.loads(first["body"])["orderId"]
    assert first["statusCode"] == 201
    assert place("first-buyer")["statusCode"] == 200  # sent twice: the same order comes back
    assert place("second-buyer")["statusCode"] == 409  # the last one is gone
    assert stock_of("tea") == 0

    simulated = network.add_robot("robot-1")
    give_to_a_robot(order_id, queued)
    assert read_order(order_id)["status"] == "ASSIGNED"
    simulated.do_next_job(wait=0)
    assert network.statuses == ["PICKING", "COMPLETED"]
    assert robot("robot-1")["status"] == "IDLE"

    path = {"pathParameters": {"orderId": order_id}}
    saved = json.loads(get_order.handler(path, None)["body"])
    assert (saved["status"], saved["robotId"]) == ("COMPLETED", "robot-1")
    assert saved["stops"] == ["L0-A1-001-02-A"]


def test_another_robot_finishes_the_order_of_a_stuck_one(add_order, queued, network, monkeypatch):
    add_order("ord-1", items=[{"location": "L0-A1-001-02-A"}])
    first = network.add_robot("robot-1")
    give_to_a_robot("ord-1", queued)
    second = network.add_robot("robot-2")
    report = first.report

    def get_stuck():
        """Halfway through the trip. By the time it wakes up, the second robot is on its way."""
        monkeypatch.setattr(first, "report", report)
        report()
        monkeypatch.setattr(watchdog, "SILENT_SECONDS", -1)
        watchdog.handler({}, None)
        assert read_order("ord-1")["status"] == "PLACED"
        give_to_a_robot("ord-1", queued)
        second.tell("accepted", orderId="ord-1", trip=2)

    monkeypatch.setattr(first, "report", get_stuck)
    first.do_next_job(wait=0)
    # The first robot woke up, finished its trip and said "delivered". Nothing happened.
    order = read_order("ord-1")
    assert (order["status"], order["robotId"], order["trip"]) == ("PICKING", "robot-2", 2)

    second.do_next_job(wait=0)
    assert read_order("ord-1")["status"] == "COMPLETED"


def test_a_job_that_cannot_be_sent_is_tried_again(add_order, monkeypatch):
    def broken(**message):
        raise ConnectionError

    monkeypatch.setattr(config, "iot", lambda: type("Iot", (), {"publish": staticmethod(broken)}))
    add_order("ord-1", status="ASSIGNED", robotId="robot-1", trip=1, stops=["L0-A1-001-02-A"])
    assert send_job.handler(in_stream("ord-1"), None) == {
        "batchItemFailures": [{"itemIdentifier": "1"}]
    }
