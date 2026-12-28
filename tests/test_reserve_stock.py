"""Aseel's exercise. These fail until src/store/reservation.py is written."""

import pytest
from botocore.exceptions import ClientError

from store.errors import DuplicateOrder, OutOfStock, StockBusy
from store.orders import get_order
from store.reservation import reserve_stock


def order(order_id, **quantities):
    return {
        "orderId": order_id,
        "status": "PLACED",
        "items": [{"productId": p, "quantity": q} for p, q in quantities.items()],
    }


def test_1_takes_stock_and_saves_the_order(client, add_product, stock_of):
    add_product("tea", stock=5)
    reserve_stock(client, "products", "orders", order("ord-1", tea=2))
    assert stock_of("tea") == 3
    assert get_order("ord-1")["status"] == "PLACED"


def test_2_takes_stock_for_every_item(client, add_product, stock_of):
    add_product("tea", stock=5)
    add_product("milk", stock=5)
    reserve_stock(client, "products", "orders", order("ord-1", tea=2, milk=5))
    assert (stock_of("tea"), stock_of("milk")) == (3, 0)


def test_3_only_one_buyer_gets_the_last_item(client, add_product, stock_of):
    add_product("tea", stock=1)
    reserve_stock(client, "products", "orders", order("ord-1", tea=1))
    with pytest.raises(OutOfStock) as error:
        reserve_stock(client, "products", "orders", order("ord-2", tea=1))
    assert error.value.product_ids == ["tea"]
    assert stock_of("tea") == 0
    assert get_order("ord-2") is None


def test_4_one_missing_item_means_nothing_is_taken(client, add_product, stock_of):
    add_product("tea", stock=5)
    add_product("milk", stock=0)
    with pytest.raises(OutOfStock) as error:
        reserve_stock(client, "products", "orders", order("ord-1", tea=1, milk=1))
    assert error.value.product_ids == ["milk"]
    assert stock_of("tea") == 5
    assert get_order("ord-1") is None


def test_5_the_same_order_twice_takes_stock_once(client, add_product, stock_of):
    add_product("tea", stock=5)
    reserve_stock(client, "products", "orders", order("ord-1", tea=2))
    with pytest.raises(DuplicateOrder):
        reserve_stock(client, "products", "orders", order("ord-1", tea=2))
    assert stock_of("tea") == 3


def test_6_repeating_the_order_that_took_the_last_item_is_a_duplicate(client, add_product):
    # Both checks fail here: the order exists AND the stock is gone. Which one matters more?
    add_product("tea", stock=1)
    reserve_stock(client, "products", "orders", order("ord-1", tea=1))
    with pytest.raises(DuplicateOrder):
        reserve_stock(client, "products", "orders", order("ord-1", tea=1))


def cancelled(client, *codes):
    """A client whose transactions are always cancelled for these reasons."""
    error = client.exceptions.TransactionCanceledException(
        {
            "Error": {"Code": "TransactionCanceledException", "Message": "cancelled"},
            "CancellationReasons": [{"Code": code} for code in codes],
        },
        "TransactWriteItems",
    )

    class CancellingClient:
        exceptions = client.exceptions

        def transact_write_items(self, **kwargs):
            raise error

    return CancellingClient()


def test_7_a_clash_with_another_order_is_stock_busy(client):
    busy = cancelled(client, "TransactionConflict", "TransactionConflict")
    with pytest.raises(StockBusy):
        reserve_stock(busy, "products", "orders", order("ord-1", tea=1))


def test_8_an_unexpected_reason_is_not_hidden(client):
    broken = cancelled(client, "ValidationError", "ValidationError")
    with pytest.raises(ClientError):
        reserve_stock(broken, "products", "orders", order("ord-1", tea=1))
