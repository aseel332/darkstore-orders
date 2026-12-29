"""IoT Core to DynamoDB: act on what a robot says it did.

Events can arrive twice or in the wrong order, so each change is made only if it still
makes sense. An event that no longer does is ignored, and that is not an error.
If this fails 3 times, the event goes to the dead-letter queue.
"""

import logging
import random
import time

from store import metrics, robots
from store.errors import RecordBusy

MAX_TRIES = 5

log = logging.getLogger()


def handler(event, context):
    if not try_again_if_busy(lambda: apply(event)):
        log.warning("Ignored an event: %s", event)
        metrics.record("EventsIgnored")


def apply(event):
    # IoT Core takes the robot's ID from the topic, not from what the message claims.
    robot_id = event["robotId"]
    match event["type"]:
        case "online":
            return robots.go_online(
                robot_id, event["sessionId"], event.get("orderId"), event.get("trip")
            )
        case "offline":
            return robots.go_offline(robot_id, event["sessionId"])
        case "lost":
            return robots.lose_robot(robot_id, event["sessionId"])
        case "accepted":
            return robots.accept_order(event["orderId"], robot_id, event["trip"])
        case "delivered":
            return robots.deliver_order(event["orderId"], robot_id, event["trip"])
        case unknown:
            raise ValueError(f"Unknown event: {unknown}")


def try_again_if_busy(change):
    for attempt in range(MAX_TRIES):
        try:
            return change()
        except RecordBusy:
            if attempt == MAX_TRIES - 1:
                raise
            time.sleep(random.uniform(0, 0.05 * 2**attempt))
