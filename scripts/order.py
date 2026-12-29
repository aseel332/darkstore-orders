"""Place an order on AWS, look one up, or follow it until it is done.

    .venv/bin/python scripts/order.py place assam-tea=2 baking-paper=1
    .venv/bin/python scripts/order.py show ord-0123456789abcdef
    .venv/bin/python scripts/order.py follow ord-0123456789abcdef

Every order gets a new key. To send the same order twice, choose one: --key my-order
"""

import argparse
import json
import time
import uuid

import stack


def item(text):
    product_id, _, quantity = text.partition("=")
    return {"productId": product_id, "quantity": int(quantity or 1)}


def follow(order_id):
    """Print each new status until the order is completed."""
    started, last = time.time(), None
    while last != "COMPLETED":
        status, order = stack.call("GET", f"/orders/{order_id}")
        if status != 200:
            raise SystemExit(f"{status} {order}")
        if order["status"] != last:
            last = order["status"]
            print(f"{time.time() - started:5.0f} s  {last:9}  {order.get('robotId', '')}")
        time.sleep(0.5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    place = commands.add_parser("place")
    place.add_argument("items", nargs="+", type=item, metavar="product=quantity")
    place.add_argument("--key", default=None)
    for command in ("show", "follow"):
        commands.add_parser(command).add_argument("order_id")
    args = parser.parse_args()

    if args.command == "follow":
        raise SystemExit(follow(args.order_id))
    if args.command == "place":
        key = args.key or str(uuid.uuid4())
        status, answer = stack.call(
            "POST", "/orders", {"items": args.items}, {"Idempotency-Key": key}
        )
    else:
        status, answer = stack.call("GET", f"/orders/{args.order_id}")
    print(status, json.dumps(answer, indent=2))
