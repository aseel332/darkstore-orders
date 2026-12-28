"""POST /orders/{orderId}/complete: the order is delivered, so its robot is free again."""

from store.http import respond
from store.orders import get_order
from store.robots import complete_order


def handler(event, context):
    order_id = event["pathParameters"]["orderId"]
    order = get_order(order_id)
    if order is None:
        return respond(404, {"error": "No such order"})
    if order["status"] == "PLACED":
        return respond(409, {"error": "This order has no robot yet"})
    if order["status"] == "ASSIGNED":
        complete_order(order_id, order["robotId"])
    return respond(200, {"orderId": order_id, "status": "COMPLETED", "robotId": order["robotId"]})
