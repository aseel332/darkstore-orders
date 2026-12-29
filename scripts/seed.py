"""Fill the shelves with the 500 products and forget every robot.

    .venv/bin/python scripts/seed.py

Running it again resets the stock. It does not delete orders. Stop the simulated robots
first: they add themselves when they connect.
"""

import json
from decimal import Decimal
from pathlib import Path

import boto3

import stack

PRODUCTS = Path(__file__).parent.parent / "data" / "products.json"
UNITS_PER_SPOT = 10  # made up: how many units each shelf spot holds


def seed(dynamodb, products_table, robots_table):
    products = json.loads(PRODUCTS.read_text(), parse_float=Decimal)
    with dynamodb.Table(products_table).batch_writer() as batch:
        for product in products:
            batch.put_item({**product, "stock": len(product["locations"]) * UNITS_PER_SPOT})
    robots = dynamodb.Table(robots_table)
    with robots.batch_writer() as batch:
        for robot in robots.scan(ConsistentRead=True)["Items"]:
            batch.delete_item(Key={"robotId": robot["robotId"]})
    return len(products)


if __name__ == "__main__":
    outputs = stack.outputs()
    count = seed(boto3.resource("dynamodb"), outputs["ProductsTable"], outputs["RobotsTable"])
    print(f"Saved {count} products")
