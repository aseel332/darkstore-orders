"""The whole journey of one order. This passes once reserve_stock is written."""

import json

from handlers import assign_robot, complete_order, get_order, place_order, publish_order


def test_one_order_from_placed_to_completed(add_product, add_robot, stock_of, queued):
    add_product("tea", stock=1)
    add_robot("robot-1")
    body = json.dumps({"items": [{"productId": "tea", "quantity": 1}]})

    def place(key):
        return place_order.handler({"headers": {"idempotency-key": key}, "body": body}, None)

    first = place("aseel-1")
    order_id = json.loads(first["body"])["orderId"]
    assert first["statusCode"] == 201
    assert place("aseel-1")["statusCode"] == 200  # sent twice: the same order comes back
    assert place("someone-else")["statusCode"] == 409  # the last one is gone
    assert stock_of("tea") == 0

    keys = {"Keys": {"orderId": {"S": order_id}}, "SequenceNumber": "1"}
    publish_order.handler({"Records": [{"dynamodb": keys}]}, None)
    [message] = queued()
    assign_robot.handler({"Records": [{"messageId": "1", "body": json.dumps(message)}]}, None)

    path = {"pathParameters": {"orderId": order_id}}
    saved = json.loads(get_order.handler(path, None)["body"])
    assert (saved["status"], saved["robotId"]) == ("ASSIGNED", "robot-1")

    complete_order.handler(path, None)
    assert json.loads(get_order.handler(path, None)["body"])["status"] == "COMPLETED"
