"""DynamoDB Streams to IoT Core: tell a robot about the order it was given.

The filter in template.yaml lets through only orders whose status is ASSIGNED.
A job can be sent twice, so robots ignore a trip they already know.
"""

import json
import logging

from store import config
from store.topics import robot_topic

log = logging.getLogger()


def handler(event, context):
    for record in event["Records"]:
        try:
            order = record["dynamodb"]["NewImage"]
            job = {
                "orderId": order["orderId"]["S"],
                "trip": int(order["trip"]["N"]),
                "stops": [stop["S"] for stop in order["stops"]["L"]],
            }
            config.iot().publish(
                topic=robot_topic(order["robotId"]["S"], "jobs"), qos=1, payload=json.dumps(job)
            )
        except Exception:
            log.exception("Could not send a job")
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
