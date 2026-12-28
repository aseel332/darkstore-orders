import json


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        # DynamoDB returns numbers as Decimal. Every number we send back is a whole number.
        "body": json.dumps(body, default=int),
    }
