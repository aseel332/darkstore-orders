"""Assign and free robots. A robot here is only a database record."""

import random

from store import config
from store.errors import AlreadyAssigned
from store.orders import now_ms

# Normal reasons for DynamoDB to cancel a transaction. Anything else is a real error.
EXPECTED = {"None", "ConditionalCheckFailed", "TransactionConflict"}


def idle_robots():
    """Robot IDs that look free. Shuffled so workers running together pick different ones."""
    # Reading the whole table is fine for a few dozen robots. Thousands would need an index.
    robots = config.dynamodb().scan(TableName=config.robots_table(), ConsistentRead=True)["Items"]
    ids = [robot["robotId"] for robot in robots if robot["status"] == "IDLE"]
    random.shuffle(ids)
    return ids


def assign_robot(order_id):
    """Give the order one idle robot and return its ID, or None if every robot is busy."""
    client = config.dynamodb()
    for robot_id in idle_robots():
        try:
            client.transact_write_items(
                TransactItems=[
                    {
                        "Update": {
                            "TableName": config.orders_table(),
                            "Key": {"orderId": order_id},
                            "UpdateExpression": "SET #s = :assigned, robotId = :robot, assignedAt = :now",
                            "ConditionExpression": "#s = :placed",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {
                                ":assigned": "ASSIGNED",
                                ":placed": "PLACED",
                                ":robot": robot_id,
                                ":now": now_ms(),
                            },
                        }
                    },
                    {
                        "Update": {
                            "TableName": config.robots_table(),
                            "Key": {"robotId": robot_id},
                            "UpdateExpression": "SET #s = :busy, orderId = :order",
                            "ConditionExpression": "#s = :idle",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {
                                ":busy": "BUSY",
                                ":idle": "IDLE",
                                ":order": order_id,
                            },
                        }
                    },
                ]
            )
            return robot_id
        except client.exceptions.TransactionCanceledException as error:
            order_reason, robot_reason = [r["Code"] for r in error.response["CancellationReasons"]]
            if not {order_reason, robot_reason} <= EXPECTED:
                raise
            if order_reason == "ConditionalCheckFailed":
                raise AlreadyAssigned(order_id) from error
            # Another worker took this robot first, so try the next one.
    return None


def complete_order(order_id, robot_id):
    """Mark the order done and free its robot. Returns False if that was already done."""
    client = config.dynamodb()
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": config.orders_table(),
                        "Key": {"orderId": order_id},
                        "UpdateExpression": "SET #s = :completed, completedAt = :now",
                        "ConditionExpression": "#s = :assigned",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":completed": "COMPLETED",
                            ":assigned": "ASSIGNED",
                            ":now": now_ms(),
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": config.robots_table(),
                        "Key": {"robotId": robot_id},
                        "UpdateExpression": "SET #s = :idle REMOVE orderId",
                        "ConditionExpression": "orderId = :order",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {":idle": "IDLE", ":order": order_id},
                    }
                },
            ]
        )
        return True
    except client.exceptions.TransactionCanceledException as error:
        codes = [r["Code"] for r in error.response["CancellationReasons"]]
        if codes[0] == "ConditionalCheckFailed":
            return False
        raise
