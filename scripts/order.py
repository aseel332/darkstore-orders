"""Place an order on AWS, or look one up.

    .venv/bin/python scripts/order.py place assam-tea=2 baking-paper=1
    .venv/bin/python scripts/order.py show ord-0123456789abcdef

Every order gets a new key. To send the same order twice, choose one: --key my-order
"""

import argparse
import json
import uuid

import stack


def item(text):
    product_id, _, quantity = text.partition("=")
    return {"productId": product_id, "quantity": int(quantity or 1)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    place = commands.add_parser("place")
    place.add_argument("items", nargs="+", type=item, metavar="product=quantity")
    place.add_argument("--key", default=None)
    show = commands.add_parser("show")
    show.add_argument("order_id")
    args = parser.parse_args()

    if args.command == "place":
        key = args.key or str(uuid.uuid4())
        status, answer = stack.call(
            "POST", "/orders", {"items": args.items}, {"Idempotency-Key": key}
        )
    else:
        status, answer = stack.call("GET", f"/orders/{args.order_id}")
    print(status, json.dumps(answer, indent=2))
