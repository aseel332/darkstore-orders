"""The order API. reserve_stock is replaced here, because it has its own tests."""

import json

import pytest

from handlers import place_order
from store.errors import DuplicateOrder, OutOfStock, StockBusy
from store.orders import order_id_for


def request(items, key="key-1", **extra):
    headers = {"idempotency-key": key} if key else {}
    return {"headers": headers, "body": json.dumps({"items": items}), **extra}


def send(event):
    response = place_order.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


@pytest.fixture
def reserve(monkeypatch):
    """Record each reservation, and raise the given errors in turn."""

    class Reserve:
        def __init__(self):
            self.orders, self.errors = [], []

        def __call__(self, client, products_table, orders_table, order):
            self.orders.append(order)
            if self.errors:
                raise self.errors.pop(0)

    fake = Reserve()
    monkeypatch.setattr(place_order, "reserve_stock", fake)
    monkeypatch.setattr(place_order.time, "sleep", lambda seconds: None)
    return fake


def test_places_an_order_with_the_stores_own_price(add_product, reserve):
    add_product("tea", stock=5, price=285)
    status, body = send(request([{"productId": "tea", "quantity": 2, "price": 1}]))
    assert status == 201
    assert body == {"orderId": order_id_for("key-1"), "status": "PLACED", "total": 570}
    assert reserve.orders[0]["items"][0]["location"] == "L0-A1-001-02-A"


def test_adds_up_a_product_listed_twice(add_product, reserve):
    add_product("tea", stock=5)
    send(request([{"productId": "tea", "quantity": 1}, {"productId": "tea", "quantity": 2}]))
    assert [item["quantity"] for item in reserve.orders[0]["items"]] == [3]


@pytest.mark.parametrize(
    "items",
    [
        [],
        "tea",
        ["tea"],
        [{"productId": "tea"}],
        [{"productId": "tea", "quantity": 0}],
        [{"productId": "tea", "quantity": -1}],
        [{"productId": "tea", "quantity": 1.5}],
        [{"productId": "tea", "quantity": True}],
        [{"productId": "tea", "quantity": 21}],
        [{"productId": "unknown", "quantity": 1}],
        [{"productId": f"p{n}", "quantity": 1} for n in range(21)],
    ],
)
def test_refuses_a_bad_order(items, add_product, reserve):
    add_product("tea", stock=5)
    status, _ = send(request(items))
    assert status == 400
    assert reserve.orders == []


def test_refuses_a_missing_key_and_a_broken_body(reserve):
    assert send(request([], key=None))[0] == 400
    assert send({"headers": {"idempotency-key": "k"}, "body": "{"})[0] == 400


def test_says_which_products_are_out_of_stock(add_product, reserve):
    add_product("tea", stock=0)
    reserve.errors = [OutOfStock(["tea"])]
    status, body = send(request([{"productId": "tea", "quantity": 1}]))
    assert (status, body["outOfStock"]) == (409, ["tea"])


def test_tries_again_after_a_clash(add_product, reserve):
    add_product("tea", stock=5)
    reserve.errors = [StockBusy(), StockBusy()]
    assert send(request([{"productId": "tea", "quantity": 1}]))[0] == 201
    assert len(reserve.orders) == 3


def test_gives_up_after_too_many_clashes(add_product, reserve):
    add_product("tea", stock=5)
    reserve.errors = [StockBusy() for _ in range(place_order.MAX_TRIES)]
    assert send(request([{"productId": "tea", "quantity": 1}]))[0] == 503


def test_a_repeated_request_returns_the_first_order(add_product, add_order, reserve):
    add_product("tea", stock=5)
    items = [{"productId": "tea", "quantity": 1}]
    add_order(order_id_for("key-1"), status="ASSIGNED", items=items, total=100)
    reserve.errors = [DuplicateOrder()]
    status, body = send(request(items))
    assert (status, body["status"], body["total"]) == (200, "ASSIGNED", 100)


def test_a_used_key_with_other_items_is_refused(add_product, add_order, reserve):
    add_product("tea", stock=5)
    add_order(order_id_for("key-1"), items=[{"productId": "tea", "quantity": 1}], total=100)
    reserve.errors = [DuplicateOrder()]
    assert send(request([{"productId": "tea", "quantity": 2}]))[0] == 409
