"""Every minute: take orders back from robots that have gone silent.

A crash breaks the robot's connection, and IoT Core tells us at once. This is for the rest:
a robot that is stuck while its connection stays open, or one that never got its job.
"""

import logging

from store import config, metrics
from store.errors import RecordBusy
from store.orders import now_ms
from store.robots import robots_that_are, take_order_back

SILENT_SECONDS = 30  # a working robot reports its position every second

log = logging.getLogger()


def handler(event, context):
    silent = silent_robots()
    failed = []
    for robot in silent:
        try:
            take_order_back(robot)
        except RecordBusy:
            pass  # its order is changing at this very moment, so look again in a minute
        except Exception:
            log.exception("Could not take an order back")
            failed.append(robot["robotId"])
    if failed:
        raise RuntimeError(f"Still stuck: {failed}")
    # An alarm goes off when this number stops coming, because then nobody is watching.
    metrics.record("SilentRobots", len(silent))


def silent_robots():
    busy = robots_that_are("BUSY")
    positions = {position["robotId"]: position for position in last_positions()}
    quiet_since = now_ms() - SILENT_SECONDS * 1000
    return [
        robot
        for robot in busy
        if last_sign_of_life(robot, positions.get(robot["robotId"], {})) < quiet_since
    ]


def last_positions():
    return config.dynamodb().scan(TableName=config.positions_table(), ConsistentRead=True)["Items"]


def last_sign_of_life(robot, position):
    """A position counts only if it is about this trip.

    Otherwise a robot that missed its new job, and is still busy with an old one, looks fine.
    """
    this_trip = (robot["orderId"], robot["trip"])
    if (position.get("orderId"), position.get("trip")) == this_trip:
        return max(position["at"], robot["assignedAt"])
    return robot["assignedAt"]
