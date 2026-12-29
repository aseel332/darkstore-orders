"""The robots, as the database sees them: OFFLINE, IDLE or BUSY with one order.

Functions that act on a robot's event return False when the event no longer makes sense,
for example because it arrived twice.
"""

import random

from store import config
from store.errors import AlreadyAssigned, RecordBusy
from store.orders import now_ms
from store.route import plan_route

# Normal reasons for DynamoDB to cancel a transaction. Anything else is a real error.
EXPECTED = {"None", "ConditionalCheckFailed", "TransactionConflict"}


def idle_robots():
    """Robot IDs that look free. Shuffled so workers running together pick different ones."""
    # Reading the whole table is fine for a few dozen robots. Thousands would need an index.
    robots = config.dynamodb().scan(TableName=config.robots_table(), ConsistentRead=True)["Items"]
    ids = [robot["robotId"] for robot in robots if robot["status"] == "IDLE"]
    random.shuffle(ids)
    return ids


def assign_robot(order):
    """Give the order one idle robot and a route. Returns the robot's ID, or None if all are busy."""
    client = config.dynamodb()
    order_id = order["orderId"]
    robots = idle_robots()
    if not robots:
        return None
    # Robots wait at the packing area, so that is where the route starts.
    stops, _ = plan_route([item["location"] for item in order["items"]])
    for robot_id in robots:
        try:
            client.transact_write_items(
                TransactItems=[
                    {
                        "Update": {
                            "TableName": config.orders_table(),
                            "Key": {"orderId": order_id},
                            "UpdateExpression": "SET #s = :assigned, robotId = :robot, "
                            "assignedAt = :now, stops = :stops",
                            "ConditionExpression": "#s = :placed",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {
                                ":assigned": "ASSIGNED",
                                ":placed": "PLACED",
                                ":robot": robot_id,
                                ":now": now_ms(),
                                ":stops": stops,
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


def update_if(table, key, change, condition, values):
    """Change one record if the condition holds. Returns whether it did."""
    client = config.dynamodb()
    try:
        client.update_item(
            TableName=table,
            Key=key,
            UpdateExpression=change,
            ConditionExpression=condition,
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues=values,
        )
        return True
    except client.exceptions.ConditionalCheckFailedException:
        return False
    except client.exceptions.TransactionConflictException as error:
        raise RecordBusy(str(key)) from error


def go_online(robot_id):
    """The robot is connected and can take orders. The first time, this adds it to the table."""
    return update_if(
        config.robots_table(),
        {"robotId": robot_id},
        "SET #s = :idle",
        "attribute_not_exists(robotId) OR #s = :offline",
        {":idle": "IDLE", ":offline": "OFFLINE"},
    )


def go_offline(robot_id):
    """The robot is leaving. A busy robot cannot leave, because an order depends on it."""
    return update_if(
        config.robots_table(),
        {"robotId": robot_id},
        "SET #s = :offline",
        "#s = :idle",
        {":idle": "IDLE", ":offline": "OFFLINE"},
    )


def accept_order(order_id, robot_id):
    """The robot got the job and starts driving."""
    return update_if(
        config.orders_table(),
        {"orderId": order_id},
        "SET #s = :picking, acceptedAt = :now",
        "#s = :assigned AND robotId = :robot",
        {":picking": "PICKING", ":assigned": "ASSIGNED", ":robot": robot_id, ":now": now_ms()},
    )


def deliver_order(order_id, robot_id):
    """The crate is at packing: complete the order and free its robot, both or neither."""
    client = config.dynamodb()
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": config.orders_table(),
                        "Key": {"orderId": order_id},
                        "UpdateExpression": "SET #s = :completed, completedAt = :now",
                        # "Delivered" can overtake "accepted" on the way here.
                        "ConditionExpression": "robotId = :robot AND #s IN (:assigned, :picking)",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": {
                            ":completed": "COMPLETED",
                            ":assigned": "ASSIGNED",
                            ":picking": "PICKING",
                            ":robot": robot_id,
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
        order_reason, robot_reason = [r["Code"] for r in error.response["CancellationReasons"]]
        if not {order_reason, robot_reason} <= EXPECTED:
            raise
        if order_reason == "ConditionalCheckFailed":
            return False
        if robot_reason == "ConditionalCheckFailed":
            raise RuntimeError(f"{robot_id} is not working on its own order {order_id}") from error
        raise RecordBusy(order_id) from error
