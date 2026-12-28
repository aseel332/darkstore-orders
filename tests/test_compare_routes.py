"""The comparison is only worth quoting if its "shortest" really is the shortest."""

import random
from itertools import permutations

from compare_routes import listed, random_orders, shortest
from store.route import plan_route, store_map


def some_orders(count):
    shelves = store_map()["shelves"]
    for codes in random_orders(random.Random(7), count):
        yield codes, list(dict.fromkeys(shelves[code] for code in codes))


def test_shortest_matches_trying_every_route():
    checked = 0
    for _, stops in some_orders(60):
        if len(stops) <= 6:
            assert shortest(stops) == min(listed(route) for route in permutations(stops))
            checked += 1
    assert checked > 20


def test_the_planner_is_never_shorter_than_the_shortest():
    for codes, stops in some_orders(100):
        assert len(plan_route(codes)[1]) - 1 >= shortest(stops)


def test_orders_have_about_the_right_number_of_products():
    sizes = [len(codes) for codes in random_orders(random.Random(7), 3000)]
    assert min(sizes) == 1 and max(sizes) <= 12
    assert 4.5 < sum(sizes) / len(sizes) < 4.9
