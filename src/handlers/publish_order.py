"""DynamoDB Streams to SQS: queue every order that needs a robot.

The filter in template.yaml lets through only orders whose status is PLACED.
If this fails, the order is still in the stream. We report the first record that failed
and Lambda starts again from there, so a saved order is never forgotten.
"""

import json
import logging

from store import config

log = logging.getLogger()


def handler(event, context):
    for record in event["Records"]:
        try:
            order_id = record["dynamodb"]["Keys"]["orderId"]["S"]
            config.sqs().send_message(
                QueueUrl=config.queue_url(), MessageBody=json.dumps({"orderId": order_id})
            )
        except Exception:
            log.exception("Could not queue an order")
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
