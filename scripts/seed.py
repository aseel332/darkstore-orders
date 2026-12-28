"""Fill the tables with the 500 products and some idle robots.

    .venv/bin/python scripts/seed.py --stack darkstore-orders

Running it again resets the stock and the robots. It does not delete orders.
"""

import argparse
import json
from decimal import Decimal
from pathlib import Path

import boto3

PRODUCTS = Path(__file__).parent.parent / "data" / "products.json"
UNITS_PER_SPOT = 10  # made up: how many units each shelf spot holds


def seed(dynamodb, products_table, robots_table, robots):
    products = json.loads(PRODUCTS.read_text(), parse_float=Decimal)
    with dynamodb.Table(products_table).batch_writer() as batch:
        for product in products:
            batch.put_item({**product, "stock": len(product["locations"]) * UNITS_PER_SPOT})
    with dynamodb.Table(robots_table).batch_writer() as batch:
        for number in range(1, robots + 1):
            batch.put_item({"robotId": f"robot-{number}", "status": "IDLE"})
    return len(products)


def stack_outputs(stack):
    [found] = boto3.client("cloudformation").describe_stacks(StackName=stack)["Stacks"]
    return {output["OutputKey"]: output["OutputValue"] for output in found["Outputs"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack", default="darkstore-orders")
    parser.add_argument("--robots", type=int, default=20)
    args = parser.parse_args()
    outputs = stack_outputs(args.stack)
    count = seed(
        boto3.resource("dynamodb"), outputs["ProductsTable"], outputs["RobotsTable"], args.robots
    )
    print(f"Saved {count} products and {args.robots} robots")
