# Exercise: reserve stock

You write one function: `reserve_stock` in [src/store/reservation.py](../src/store/reservation.py). It stops the store from selling the same item twice.

## The problem

One packet of tea is left. Two people order it at the same moment. The obvious code reads the stock, checks it, then writes the new number:

| Time | Order A | Order B |
|---|---|---|
| 1 | reads stock: 1 | |
| 2 | | reads stock: 1 |
| 3 | writes stock: 0 | |
| 4 | | writes stock: 0 |

Both orders think they got the tea. This is a **race condition**.

## The fix

**1. Make DynamoDB do the check.** Don't read first. Send one instruction: "take 1 away, but only if there is at least 1". That is a **conditional write**. DynamoDB does the check and the change as one step, so nobody can get in between.

**2. Make everything happen together.** An order can hold tea and milk. If the milk is gone, the tea must not be taken. Saving the order belongs in the same step too. That is a **transaction**: every action works, or none do.

DynamoDB calls this `transact_write_items`. It takes a list of actions:

```python
client.transact_write_items(TransactItems=[action, action, ...])
```

Here are the two kinds of action you need, shown on a made-up library so the thinking is still yours:

```python
# Change a record, but only if a condition is true
{
    "Update": {
        "TableName": "books",
        "Key": {"isbn": "123"},
        "UpdateExpression": "SET copies = copies + :extra",
        "ConditionExpression": "copies < :limit",
        "ExpressionAttributeValues": {":extra": 1, ":limit": 10},
    }
}

# Save a new record, but only if there isn't one with this key already
{
    "Put": {
        "TableName": "members",
        "Item": {"memberId": "m-1", "name": "Asha"},
        "ConditionExpression": "attribute_not_exists(memberId)",
    }
}
```

## When DynamoDB says no

It raises `client.exceptions.TransactionCanceledException`. Inside is one reason per action, **in the same order as your list**:

```python
error.response["CancellationReasons"]
# [{"Code": "None"}, {"Code": "ConditionalCheckFailed"}]
```

| Code | Meaning |
|---|---|
| `None` | this action was fine |
| `ConditionalCheckFailed` | your condition was false |
| `TransactionConflict` | another order was changing the same record right then |

Your job is to turn those codes into `DuplicateOrder`, `OutOfStock([...])` or `StockBusy`. If the reason is anything else, raise the original error again so a real bug isn't hidden.

## Steps

1. Build the list of actions: one for the order, and one for each item. Make tests 1 and 2 pass.
2. Add the conditions and handle `ConditionalCheckFailed`. Tests 3, 4 and 5.
3. Think about test 6. Both conditions fail. Which answer should the customer get, and why?
4. Handle the last two cases. Tests 7 and 8.

```bash
.venv/bin/pytest tests/test_reserve_stock.py -x
```

`-x` stops at the first failure, so you can work on one test at a time.

## Can you explain it?

- Why is "read the stock, then write it" unsafe, even if the code is very fast?
- Why does saving the order belong in the same transaction as taking the stock?
- What happens to the tea if the milk is out of stock?
- Someone buys the last tea, loses signal and sends the same order again. What should they see?
