"""The stream reader: every saved order reaches the queue."""

from handlers import publish_order


def record(order_id, number):
    return {
        "eventName": "INSERT",
        "dynamodb": {"Keys": {"orderId": {"S": order_id}}, "SequenceNumber": number},
    }


def test_queues_every_saved_order(queued):
    event = {"Records": [record("ord-1", "1"), record("ord-2", "2")]}
    assert publish_order.handler(event, None) == {"batchItemFailures": []}
    assert sorted(message["orderId"] for message in queued()) == ["ord-1", "ord-2"]


def test_asks_to_restart_from_the_first_failure(monkeypatch):
    event = {"Records": [record("ord-1", "1"), record("ord-2", "2")]}
    monkeypatch.setenv("ORDER_QUEUE_URL", "https://sqs.us-west-2.amazonaws.com/0/missing")
    assert publish_order.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "1"}]}
