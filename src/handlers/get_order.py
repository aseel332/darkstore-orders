"""GET /orders/{orderId}: read an order back."""

from store.http import respond
from store.orders import get_order


def handler(event, context):
    order = get_order(event["pathParameters"]["orderId"])
    if order is None:
        return respond(404, {"error": "No such order"})
    return respond(200, order)
