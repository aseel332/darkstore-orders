"""The load test must notice each kind of failure, or its zeros mean nothing."""

import pytest

from load_test import Customer, Reply, find_problems


def good_run():
    """Two teas and one milk are ordered by two customers, and one is told tea is sold out."""
    first, second, late = Customer({"tea": 2}), Customer({"milk": 1}), Customer({"tea": 1})
    return {
        "replies": [
            Reply(first, 201, "ord-1", 0.1, []),
            Reply(first, 200, "ord-1", 0.1, []),
            Reply(second, 201, "ord-2", 0.4, [503]),
            Reply(late, 409, None, 0.1, []),
        ],
        "orders": [
            {
                "orderId": "ord-1",
                "status": "COMPLETED",
                "items": [{"productId": "tea", "quantity": 2}],
            },
            {
                "orderId": "ord-2",
                "status": "COMPLETED",
                "items": [{"productId": "milk", "quantity": 1}],
            },
        ],
        "stock_before": {"tea": 2, "milk": 5},
        "stock_after": {"tea": 0, "milk": 4},
        "robots": [{"robotId": "robot-1", "status": "OFFLINE"}],
        "assignments": 2,
    }


def found(run):
    return {problem for problem, count in find_problems(**run).items() if count}


def test_a_good_run_has_no_problems():
    assert found(good_run()) == set()


def oversell(run):
    run["orders"][0]["items"][0]["quantity"] = 3


def lose_stock(run):
    run["stock_after"]["milk"] = 3


def lose_an_order(run):
    run["orders"].pop()
    run["stock_after"]["milk"] = 5
    run["assignments"] = 1


def order_twice(run):
    run["replies"][1].order_id = "ord-3"
    run["orders"].append({"orderId": "ord-3", "status": "COMPLETED", "items": []})
    run["assignments"] = 3


def save_an_unknown_order(run):
    run["orders"].append({"orderId": "ord-9", "status": "COMPLETED", "items": []})
    run["assignments"] = 3


def leave_an_order_waiting(run):
    run["orders"][0]["status"] = "PLACED"


def assign_two_robots(run):
    run["assignments"] = 3


def forget_a_robot(run):
    run["robots"][0]["status"] = "BUSY"


def give_up(run):
    run["replies"][3].status = 503


def test_a_customer_with_one_good_answer_did_not_give_up():
    run = good_run()
    run["replies"][1].status = 503
    assert found(run) == set()


@pytest.mark.parametrize(
    ("break_it", "expected"),
    [
        (oversell, {"oversold items", "products with the wrong stock left"}),
        (lose_stock, {"products with the wrong stock left"}),
        (lose_an_order, {"accepted orders that are missing"}),
        (order_twice, {"customers with two orders"}),
        (save_an_unknown_order, {"orders nobody was told about"}),
        (leave_an_order_waiting, {"accepted orders that never finished"}),
        (assign_two_robots, {"extra robot assignments"}),
        (forget_a_robot, {"robots still busy at the end"}),
        (give_up, {"customers who gave up"}),
    ],
)
def test_notices(break_it, expected):
    run = good_run()
    break_it(run)
    assert found(run) == expected
