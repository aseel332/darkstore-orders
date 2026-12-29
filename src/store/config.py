"""AWS connections, and the names that template.yaml passes in as environment variables."""

import os
from functools import cache

import boto3


@cache
def dynamodb():
    # This client accepts plain Python values, so we write "PLACED" instead of {"S": "PLACED"}.
    return boto3.resource("dynamodb").meta.client


@cache
def sqs():
    return boto3.client("sqs")


@cache
def iot():
    return boto3.client("iot-data")


def products_table():
    return os.environ["PRODUCTS_TABLE"]


def orders_table():
    return os.environ["ORDERS_TABLE"]


def robots_table():
    return os.environ["ROBOTS_TABLE"]


def positions_table():
    return os.environ["POSITIONS_TABLE"]


def queue_url():
    return os.environ["ORDER_QUEUE_URL"]
