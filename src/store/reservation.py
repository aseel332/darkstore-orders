"""Reserve stock and save the order in one all-or-nothing step."""

from store.errors import DuplicateOrder, OutOfStock, StockBusy


def reserve_stock(client, products_table, orders_table, order):
    """Take stock for every item and save the order, or change nothing at all.

    Raises DuplicateOrder if the order is already saved, OutOfStock if a product has too
    little stock, and StockBusy if another order changed the same stock at that moment.
    """
    save_order = {
        "Put": {
            "TableName": orders_table,
            "Item": order,
            "ConditionExpression": "attribute_not_exists(orderId)",
        }
    }
    # DynamoDB checks and changes the stock in one step. Reading it first and writing it
    # after would leave a gap where two orders could both see the last item.
    take_stock = [
        {
            "Update": {
                "TableName": products_table,
                "Key": {"id": item["productId"]},
                "UpdateExpression": "SET stock = stock - :quantity",
                "ConditionExpression": "stock >= :quantity",
                "ExpressionAttributeValues": {":quantity": item["quantity"]},
            }
        }
        for item in order["items"]
    ]
    try:
        client.transact_write_items(TransactItems=[save_order, *take_stock])
    except client.exceptions.TransactionCanceledException as error:
        # DynamoDB gives one reason per action, in the order we sent them.
        order_reason, *stock_reasons = [
            reason["Code"] for reason in error.response["CancellationReasons"]
        ]
        # Check this first. If an order that took the last item is sent again, both checks
        # fail, and the customer should hear "already ordered", not "sold out".
        if order_reason == "ConditionalCheckFailed":
            raise DuplicateOrder(order["orderId"]) from error
        sold_out = [
            item["productId"]
            for item, reason in zip(order["items"], stock_reasons, strict=True)
            if reason == "ConditionalCheckFailed"
        ]
        if sold_out:
            raise OutOfStock(sold_out) from error
        if "TransactionConflict" in (order_reason, *stock_reasons):
            raise StockBusy(order["orderId"]) from error
        raise
