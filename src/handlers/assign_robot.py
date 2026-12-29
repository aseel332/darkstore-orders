"""SQS worker: give each queued order one robot and a route.

SQS can deliver the same message twice, so running this twice must be harmless.
"""

import json
import logging

from store import config, metrics
from store.errors import AlreadyAssigned, NoRobotFree
from store.orders import get_order, now_ms
from store.robots import assign_robot

WAIT_SECONDS = 10
MAX_WAITS = 60

log = logging.getLogger()


def handler(event, context):
    failures = []
    for record in event["Records"]:
        try:
            process(json.loads(record["body"]))
        except Exception:
            # Only this message goes back to the queue. After 3 failures SQS moves it
            # to the dead-letter queue.
            log.exception("Could not assign a robot")
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def process(message):
    order = get_order(message["orderId"])
    if order is None:
        raise LookupError(f"No such order: {message['orderId']}")
    if order["status"] != "PLACED":
        metrics.record("RepeatedMessages")
        return
    try:
        robot_id = assign_robot(order)
    except AlreadyAssigned:
        metrics.record("RepeatedMessages")
        return
    if robot_id is None:
        wait_for_robot(message)
        return
    metrics.record("RobotsAssigned")
    metrics.record("TimeToAssign", now_ms() - int(order["placedAt"]), "Milliseconds")


def wait_for_robot(message):
    """Busy robots are normal, not an error, so queue the order again with a short delay.

    The limit stops an order from going round forever and using up AWS credits.
    """
    waits = message.get("waits", 0) + 1
    if waits > MAX_WAITS:
        raise NoRobotFree(message["orderId"])
    config.sqs().send_message(
        QueueUrl=config.queue_url(),
        MessageBody=json.dumps({"orderId": message["orderId"], "waits": waits}),
        DelaySeconds=WAIT_SECONDS,
    )
