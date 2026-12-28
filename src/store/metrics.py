"""Send numbers to CloudWatch by printing them.

CloudWatch turns log lines in this format into metrics, so a Lambda needs no extra
permission and no extra network call. AWS calls it the embedded metric format.
"""

import json
import time


def record(name, value=1, unit="Count"):
    print(
        json.dumps(
            {
                "_aws": {
                    "Timestamp": int(time.time() * 1000),
                    "CloudWatchMetrics": [
                        {
                            "Namespace": "DarkstoreOrders",
                            "Dimensions": [[]],
                            "Metrics": [{"Name": name, "Unit": unit}],
                        }
                    ],
                },
                name: value,
            }
        )
    )
