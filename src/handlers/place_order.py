"""POST /orders: check the order, reserve stock and save it.

This Lambda does not send anything to SQS. Saving the order is enough, because
publish_order.py is told about every saved order by DynamoDB Streams.
"""

import base64
import json
import random
import time

from store import config, metrics
from store.errors import DuplicateOrder, InvalidOrder, OutOfStock, StockBusy
from store.http import respond
from store.orders import build_order, get_order, order_id_for, read_items
from store.reservation import reserve_stock

MAX_TRIES = 6


def handler(event, context):
    key = event.get("headers", {}).get("idempotency-key", "").strip()
    if not key:
        return respond(400, {"error": "Send an Idempotency-Key header"})
    order_id = order_id_for(key)
    try:
        wanted = read_items(read_body(event))
        order = build_order(order_id, wanted)
        reserve_with_retries(order)
    except InvalidOrder as error:
        return respond(400, {"error": str(error)})
    except OutOfStock as error:
        metrics.record("OrdersOutOfStock")
        return respond(409, {"error": str(error), "outOfStock": error.product_ids})
    except StockBusy:
        metrics.record("OrdersStockBusy")
        return respond(503, {"error": "The store is busy. Send the same request again."})
    except DuplicateOrder:
        return repeat_response(order_id, wanted)
    metrics.record("OrdersPlaced")
    return respond(201, {"orderId": order_id, "status": order["status"], "total": order["total"]})


def read_body(event):
    body = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body)
        return json.loads(body)
    except ValueError as error:
        raise InvalidOrder("The body must be JSON") from error


def reserve_with_retries(order):
    """Try again when two orders clash. The random wait stops them clashing again in step."""
    for attempt in range(MAX_TRIES):
        try:
            return reserve_stock(
                config.dynamodb(), config.products_table(), config.orders_table(), order
            )
        except StockBusy:
            if attempt == MAX_TRIES - 1:
                raise
            time.sleep(random.uniform(0, 0.02 * 2**attempt))


def repeat_response(order_id, wanted):
    """The same request sent twice gets the first order back. A changed one is refused."""
    metrics.record("OrdersRepeated")
    saved = get_order(order_id)
    if {item["productId"]: item["quantity"] for item in saved["items"]} != wanted:
        return respond(409, {"error": "This Idempotency-Key was already used for other items"})
    return respond(200, {"orderId": order_id, "status": saved["status"], "total": saved["total"]})
