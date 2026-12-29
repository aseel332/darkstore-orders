"""The whole journey of one order, with a simulated robot and only the network left out."""

import json

import pytest
from boto3.dynamodb.types import TypeSerializer
from simulator.robot import Robot

from handlers import assign_robot, get_order, place_order, publish_order, robot_event, send_job
from store import config
from store.orders import get_order as read_order


class Network:
    """Carries jobs to the robot and its events back, in place of IoT Core."""

    def __init__(self):
        self.now = 0.0
        self.jobs = []
        self.statuses = []

    def publish(self, topic, qos, payload):
        assert topic == "store/1/robots/robot-1/jobs"
        self.jobs.append(json.loads(payload))

    def send(self, kind, **message):
        if kind == "events":
            robot_event.handler({**message, "robotId": "robot-1"}, None)
            if "orderId" in message:
                self.statuses.append(read_order(message["orderId"])["status"])

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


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

    simulated = Robot("robot-1", network, clock=network.clock, sleep=network.sleep)
    network.send("events", type="online")
    publish_order.handler(in_stream(order_id), None)
    [message] = queued()
    assign_robot.handler({"Records": [{"messageId": "1", "body": json.dumps(message)}]}, None)
    assert read_order(order_id)["status"] == "ASSIGNED"

    assert send_job.handler(in_stream(order_id), None) == {"batchItemFailures": []}
    [job] = network.jobs
    simulated.do(job)
    assert network.statuses == ["PICKING", "COMPLETED"]
    assert robot("robot-1") == {"robotId": "robot-1", "status": "IDLE"}

    path = {"pathParameters": {"orderId": order_id}}
    saved = json.loads(get_order.handler(path, None)["body"])
    assert (saved["status"], saved["robotId"]) == ("COMPLETED", "robot-1")
    assert saved["stops"] == ["L0-A1-001-02-A"]


def test_a_job_that_cannot_be_sent_is_tried_again(add_order, monkeypatch):
    def broken(**message):
        raise ConnectionError

    monkeypatch.setattr(config, "iot", lambda: type("Iot", (), {"publish": staticmethod(broken)}))
    add_order("ord-1", status="ASSIGNED", robotId="robot-1", stops=["L0-A1-001-02-A"])
    assert send_job.handler(in_stream("ord-1"), None) == {
        "batchItemFailures": [{"itemIdentifier": "1"}]
    }
