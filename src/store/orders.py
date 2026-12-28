"""Build orders and read them back."""

import hashlib
import time

from store import config
from store.errors import InvalidOrder, StockBusy

MAX_PRODUCTS = 20
MAX_QUANTITY = 20


def now_ms():
    return int(time.time() * 1000)


def order_id_for(idempotency_key):
    """The same key always gives the same order ID, so a repeated request finds the first order."""
    return "ord-" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]


def read_items(body):
    """Check the requested items and return {product_id: quantity}, adding up repeats."""
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not items:
        raise InvalidOrder("Send at least one item")
    wanted = {}
    for item in items:
        product_id = item.get("productId") if isinstance(item, dict) else None
        quantity = item.get("quantity") if isinstance(item, dict) else None
        if not isinstance(product_id, str) or not product_id:
            raise InvalidOrder("Every item needs a productId")
        if type(quantity) is not int or quantity < 1:
            raise InvalidOrder("Every quantity must be a whole number of 1 or more")
        wanted[product_id] = wanted.get(product_id, 0) + quantity
    if len(wanted) > MAX_PRODUCTS:
        raise InvalidOrder(f"An order can have at most {MAX_PRODUCTS} different products")
    if max(wanted.values()) > MAX_QUANTITY:
        raise InvalidOrder(f"An order can have at most {MAX_QUANTITY} of one product")
    return wanted


def build_order(order_id, wanted):
    """Look up names, prices and shelf spots. The customer never gets to choose the price."""
    table = config.products_table()
    response = config.dynamodb().batch_get_item(
        RequestItems={table: {"Keys": [{"id": product_id} for product_id in wanted]}}
    )
    if response.get("UnprocessedKeys"):
        raise StockBusy("DynamoDB could not read every product")
    products = {product["id"]: product for product in response["Responses"][table]}
    unknown = [product_id for product_id in wanted if product_id not in products]
    if unknown:
        raise InvalidOrder(f"Unknown products: {', '.join(unknown)}")
    items = [
        {
            "productId": product_id,
            "name": products[product_id]["name"],
            "quantity": quantity,
            "price": products[product_id]["price"],
            "location": products[product_id]["locations"][0],
        }
        for product_id, quantity in wanted.items()
    ]
    return {
        "orderId": order_id,
        "status": "PLACED",
        "items": items,
        "total": sum(item["price"] * item["quantity"] for item in items),
        "placedAt": now_ms(),
    }


def get_order(order_id):
    # A consistent read always sees the latest write.
    response = config.dynamodb().get_item(
        TableName=config.orders_table(), Key={"orderId": order_id}, ConsistentRead=True
    )
    return response.get("Item")
