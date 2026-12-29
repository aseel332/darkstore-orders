"""Every test gets fresh, fake AWS tables and a fake queue. Nothing here touches real AWS."""

import json

import boto3
import pytest
from moto import mock_aws

from store import config


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    for name, value in {
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_SESSION_TOKEN": "test",
        "AWS_DEFAULT_REGION": "us-west-2",
        "PRODUCTS_TABLE": "products",
        "ORDERS_TABLE": "orders",
        "ROBOTS_TABLE": "robots",
        "POSITIONS_TABLE": "positions",
    }.items():
        monkeypatch.setenv(name, value)
    with mock_aws():
        config.dynamodb.cache_clear()
        config.sqs.cache_clear()
        for table, key in {
            "products": "id",
            "orders": "orderId",
            "robots": "robotId",
            "positions": "robotId",
        }.items():
            config.dynamodb().create_table(
                TableName=table,
                BillingMode="PAY_PER_REQUEST",
                AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
                KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
            )
        url = config.sqs().create_queue(QueueName="orders")["QueueUrl"]
        monkeypatch.setenv("ORDER_QUEUE_URL", url)
        yield


@pytest.fixture
def add_product():
    def add(product_id, stock, price=100):
        config.dynamodb().put_item(
            TableName="products",
            Item={
                "id": product_id,
                "name": product_id.title(),
                "price": price,
                "stock": stock,
                "locations": ["L0-A1-001-02-A"],
            },
        )

    return add


@pytest.fixture
def add_robot():
    def add(robot_id, status="IDLE"):
        config.dynamodb().put_item(
            TableName="robots", Item={"robotId": robot_id, "status": status, "sessionId": 1}
        )

    return add


@pytest.fixture
def add_order():
    def add(order_id, status="PLACED", **extra):
        config.dynamodb().put_item(
            TableName="orders",
            Item={"orderId": order_id, "status": status, "placedAt": 1, "items": [], **extra},
        )

    return add


@pytest.fixture
def stock_of():
    def read(product_id):
        item = config.dynamodb().get_item(TableName="products", Key={"id": product_id})["Item"]
        return int(item["stock"])

    return read


@pytest.fixture
def robot():
    def read(robot_id):
        return config.dynamodb().get_item(TableName="robots", Key={"robotId": robot_id})["Item"]

    return read


@pytest.fixture
def queued():
    """Read the messages waiting in the queue, whatever their delay."""

    def read():
        received = config.sqs().receive_message(QueueUrl=config.queue_url(), MaxNumberOfMessages=10)
        return [json.loads(message["Body"]) for message in received.get("Messages", [])]

    return read


@pytest.fixture
def client():
    return boto3.resource("dynamodb").meta.client
