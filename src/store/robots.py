"""The robots, as the database sees them: OFFLINE, IDLE or BUSY with one order.

Two numbers tell old news from new:

- A trip number. It goes up each time an order is given to a robot, and the robot repeats it
  in every message. If a robot fails and its order moves on, the old trip can change nothing.
- A session ID: the time the robot connected. A newer connection has a higher one, so the
  goodbye of an old connection cannot switch off a robot that is already back.

Functions that act on a robot's event return False when the event no longer makes sense.
"""

import logging
import random

from store import config, metrics
from store.errors import AlreadyAssigned, RecordBusy
from store.orders import now_ms
from store.route import plan_route

# Normal reasons for DynamoDB to cancel a transaction. Anything else is a real error.
EXPECTED = {"None", "ConditionalCheckFailed", "TransactionConflict"}

log = logging.getLogger()


def robots_that_are(status):
    # Reading the whole table is fine for a few dozen robots. Thousands would need an index.
    robots = config.dynamodb().scan(TableName=config.robots_table(), ConsistentRead=True)["Items"]
    return [robot for robot in robots if robot["status"] == status]


def idle_robots():
    """Robot IDs that look free. Shuffled so workers running together pick different ones."""
    ids = [robot["robotId"] for robot in robots_that_are("IDLE")]
    random.shuffle(ids)
    return ids


def read_robot(robot_id):
    response = config.dynamodb().get_item(
        TableName=config.robots_table(), Key={"robotId": robot_id}, ConsistentRead=True
    )
    return response.get("Item")


def assign_robot(order):
    """Give the order one idle robot and a route. Returns the robot's ID, or None if all are busy."""
    order_id = order["orderId"]
    trip = int(order.get("trip", 0)) + 1
    robots = idle_robots()
    if not robots:
        return None
    # Robots wait at the packing area, so that is where the route starts.
    stops, _ = plan_route([item["location"] for item in order["items"]])
    for robot_id in robots:
        now = now_ms()
        try:
            order_fits, robot_fits = change_both(
                order_change(
                    order_id,
                    "SET #s = :assigned, robotId = :robot, trip = :trip, "
                    "assignedAt = :now, stops = :stops",
                    # Without the trip, a slow worker could reuse the number of a failed trip.
                    "#s = :placed AND (attribute_not_exists(trip) OR trip < :trip)",
                    assigned="ASSIGNED",
                    placed="PLACED",
                    robot=robot_id,
                    trip=trip,
                    now=now,
                    stops=stops,
                ),
                robot_change(
                    robot_id,
                    "SET #s = :busy, orderId = :order, trip = :trip, assignedAt = :now",
                    "#s = :idle",
                    busy="BUSY",
                    idle="IDLE",
                    order=order_id,
                    trip=trip,
                    now=now,
                ),
            )
        except RecordBusy:
            continue
        if not order_fits:
            raise AlreadyAssigned(order_id)
        if robot_fits:
            return robot_id
        # Another worker took this robot first, so try the next one.
    return None


def go_online(robot_id, session_id, order_id=None, trip=None):
    """The robot has connected, or says that it is still there. The first time adds it.

    It also says which trip it is on, if any. That tells a robot that only lost its
    connection from one whose program started again and has forgotten its order.
    """
    robot = read_robot(robot_id)
    if robot and robot["status"] == "BUSY":
        if (robot["orderId"], robot["trip"]) == (order_id, trip):
            return apply(
                robot_change(
                    robot_id,
                    "SET sessionId = :session",
                    "#s = :busy AND orderId = :order AND trip = :trip AND sessionId <= :session",
                    busy="BUSY",
                    order=order_id,
                    trip=trip,
                    session=session_id,
                )
            )
        if session_id <= robot["sessionId"]:
            return False  # it said this just before it was given the order
        if not take_order_back(robot):
            raise RecordBusy(robot_id)  # it changed since we read it, so look again
    return apply(
        robot_change(
            robot_id,
            "SET #s = :idle, sessionId = :session",
            "(attribute_not_exists(robotId) OR #s <> :busy) "
            "AND (attribute_not_exists(sessionId) OR sessionId <= :session)",
            idle="IDLE",
            busy="BUSY",
            session=session_id,
        )
    )


def go_offline(robot_id, session_id):
    """The robot is leaving. A busy robot cannot leave, because an order depends on it."""
    return apply(
        robot_change(
            robot_id,
            "SET #s = :offline",
            "#s = :idle AND sessionId = :session",
            offline="OFFLINE",
            idle="IDLE",
            session=session_id,
        )
    )


def lose_robot(robot_id, session_id):
    """The robot's connection broke without a goodbye, so IoT Core sent its last will."""
    robot = read_robot(robot_id)
    if not robot or robot["status"] == "OFFLINE" or robot["sessionId"] != session_id:
        return False
    if robot["status"] == "BUSY":
        gone = take_order_back(robot)
    else:
        gone = go_offline(robot_id, session_id)
    if not gone:
        raise RecordBusy(robot_id)  # it changed since we read it, so look again
    return True


def accept_order(order_id, robot_id, trip):
    """The robot got the job and starts driving."""
    return apply(
        order_change(
            order_id,
            "SET #s = :picking, acceptedAt = :now",
            "#s = :assigned AND robotId = :robot AND trip = :trip",
            picking="PICKING",
            assigned="ASSIGNED",
            robot=robot_id,
            trip=trip,
            now=now_ms(),
        )
    )


def deliver_order(order_id, robot_id, trip):
    """The crate is at packing: complete the order and free its robot."""
    # "Delivered" can overtake "accepted" on the way here, so ASSIGNED is fine too.
    return end_trip(
        order_id, robot_id, trip, "SET #s = :new, completedAt = :now", "COMPLETED", "IDLE"
    )


def take_order_back(robot):
    """The robot has failed. Its order needs another one, so it is PLACED again.

    From here it goes the same way as a new order: the stream puts it in the queue.
    """
    order_id, robot_id, trip = robot["orderId"], robot["robotId"], robot["trip"]
    change = "SET #s = :new, releasedAt = :now REMOVE robotId, stops, assignedAt, acceptedAt"
    if not end_trip(order_id, robot_id, trip, change, "PLACED", "OFFLINE"):
        return False
    log.warning("Took %s back from %s, trip %s", order_id, robot_id, trip)
    metrics.record("OrdersRescued")
    return True


def end_trip(order_id, robot_id, trip, change, order_status, robot_status):
    """Change the order and let go of its robot, if this trip is still going on."""
    order_fits, robot_fits = change_both(
        order_change(
            order_id,
            change,
            "robotId = :robot AND trip = :trip AND #s IN (:assigned, :picking)",
            new=order_status,
            assigned="ASSIGNED",
            picking="PICKING",
            robot=robot_id,
            trip=trip,
            now=now_ms(),
        ),
        robot_change(
            robot_id,
            "SET #s = :new REMOVE orderId, trip, assignedAt",
            "#s = :busy AND orderId = :order AND trip = :trip",
            new=robot_status,
            busy="BUSY",
            order=order_id,
            trip=trip,
        ),
    )
    if order_fits != robot_fits:
        raise RuntimeError(f"{order_id} and {robot_id} disagree about trip {trip}")
    return order_fits


def order_change(order_id, update, only_if, **values):
    return change(config.orders_table(), {"orderId": order_id}, update, only_if, values)


def robot_change(robot_id, update, only_if, **values):
    return change(config.robots_table(), {"robotId": robot_id}, update, only_if, values)


def change(table, key, update, only_if, values):
    """Describe a change to one record, and what must be true for it to happen."""
    return {
        "TableName": table,
        "Key": key,
        "UpdateExpression": update,
        "ConditionExpression": only_if,
        "ExpressionAttributeNames": {"#s": "status"},  # DynamoDB reserves the word "status"
        "ExpressionAttributeValues": {f":{name}": value for name, value in values.items()},
    }


def apply(change):
    """Make one change if its condition holds. Returns whether it did."""
    client = config.dynamodb()
    try:
        client.update_item(**change)
        return True
    except client.exceptions.ConditionalCheckFailedException:
        return False
    except client.exceptions.TransactionConflictException as error:
        raise RecordBusy(str(change["Key"])) from error


def change_both(order, robot):
    """Make both changes or neither. Returns whether each condition held: (order, robot)."""
    client = config.dynamodb()
    try:
        client.transact_write_items(TransactItems=[{"Update": order}, {"Update": robot}])
        return True, True
    except client.exceptions.TransactionCanceledException as error:
        reasons = [reason["Code"] for reason in error.response["CancellationReasons"]]
        if not set(reasons) <= EXPECTED:
            raise
        if "TransactionConflict" in reasons:
            raise RecordBusy(str(order["Key"])) from error
        order_reason, robot_reason = reasons
        return order_reason == "None", robot_reason == "None"
