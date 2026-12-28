import json
from itertools import pairwise
from pathlib import Path

import pytest

from store.route import metres, plan_route, spread, store_map, way_to_nearest

PRODUCTS = json.loads((Path(__file__).parent.parent / "data" / "products.json").read_text())

# S is the start, and the two goals are A and B. B looks closer, but it is behind a wall.
SMALL = [
    "A....S#B",
    "......#.",
    "......#.",
    "........",
]
FLOOR = ["".join("#" if square == "#" else "." for square in row) for row in SMALL]
START, A, B = (5, 0), (0, 0), (7, 0)


def test_goes_round_walls():
    way = way_to_nearest(FLOOR, START, {B})
    assert way[0] == START and way[-1] == B
    assert len(way) - 1 == 8  # three down, two across, three up


def test_nearest_is_by_driving_and_not_in_a_straight_line():
    assert way_to_nearest(FLOOR, START, {A, B})[-1] == A


def test_the_way_is_never_longer_than_it_has_to_be():
    empty_room = ["......"] * 6
    for goal in [(column, row) for column in range(6) for row in range(6)]:
        way = way_to_nearest(empty_room, (2, 3), {goal})
        assert len(way) - 1 == abs(goal[0] - 2) + abs(goal[1] - 3)


def test_a_blocked_goal_is_an_error():
    with pytest.raises(LookupError):
        way_to_nearest([".#."], (0, 0), {(2, 0)})


def test_already_there():
    assert way_to_nearest(FLOOR, START, {START}) == [START]


def test_every_shelf_can_be_reached_from_packing_and_charging():
    store = store_map()
    from_packing = {cell for cell, _ in spread(store["floor"], store["packing"])}
    assert set(store["shelves"].values()) <= from_packing
    assert store["charging"] in from_packing


def test_every_product_is_on_the_map():
    shelves = store_map()["shelves"]
    assert [p["id"] for p in PRODUCTS if not set(p["locations"]) <= shelves.keys()] == []


def test_a_route_visits_every_shelf_and_ends_at_packing():
    store = store_map()
    codes = [product["locations"][0] for product in PRODUCTS[::60]]
    order, way = plan_route(codes, start=store["charging"])

    assert sorted(order) == sorted(codes)
    assert way[0] == store["charging"] and way[-1] == store["packing"]
    # The robot passes the shelves in the order it was told.
    passed = iter(way)
    assert all(store["shelves"][code] in passed for code in dict.fromkeys(order))


def test_a_route_only_uses_floor_and_never_jumps():
    store = store_map()
    _, way = plan_route([product["locations"][0] for product in PRODUCTS[::60]])

    assert all(store["floor"][row][column] == "." for column, row in way)
    steps = [abs(a - c) + abs(b - d) for (a, b), (c, d) in pairwise(way)]
    assert set(steps) == {1}


def test_shelves_above_each_other_are_one_stop():
    shelves = store_map()["shelves"]
    low = "L0-A1-001-02-A"
    high = next(code for code, cell in shelves.items() if cell == shelves[low] and code != low)

    order, way = plan_route([low, high])

    assert sorted(order) == sorted([low, high])
    assert metres(way) == metres(plan_route([low])[1])


def test_an_unknown_shelf_is_an_error():
    with pytest.raises(KeyError):
        plan_route(["L9-Z9-999-99-Z"])
