"""Compare three ways to choose which shelf comes next, over thousands of made-up orders.

    PYTHONPATH=src .venv/bin/python scripts/compare_routes.py --orders 5000

Popular products are ordered more often. Every drive starts and ends at the packing area.
Uses no AWS.
"""

import argparse
import json
import math
import random
import statistics
import time
from functools import cache

from seed import PRODUCTS
from store.route import metres, plan_route, spread, store_map

PRODUCTS_PER_ORDER = 4.7  # average, from the 3D store's research


@cache
def steps_from(start):
    """How many squares away everything is."""
    steps = {}
    for cell, came_from in spread(store_map()["floor"], start):
        steps[cell] = 0 if came_from is None else steps[came_from] + 1
    return steps


def listed(stops):
    """Visit the shelves in the order the customer listed the products."""
    packing = store_map()["packing"]
    return sum(steps_from(a)[b] for a, b in zip([packing, *stops], [*stops, packing], strict=True))


def shortest(stops):
    """The shortest route there is.

    Gives the same answer as trying every route. It saves work by remembering, for each
    group of visited shelves and the last one of them, only the shortest way to do that
    (the Held-Karp method).
    """
    packing = store_map()["packing"]
    best = {(1 << i, i): steps_from(packing)[stop] for i, stop in enumerate(stops)}
    everything = (1 << len(stops)) - 1
    for visited in range(1, everything + 1):
        for last in range(len(stops)):
            if (visited, last) not in best:
                continue
            so_far, distance = best[visited, last], steps_from(stops[last])
            for i, stop in enumerate(stops):
                if not visited >> i & 1:
                    key = (visited | 1 << i, i)
                    best[key] = min(best.get(key, math.inf), so_far + distance[stop])
    return min(best[everything, i] + steps_from(stop)[packing] for i, stop in enumerate(stops))


def random_orders(rng, count):
    """The number of products follows a Poisson curve that starts at 1 and stops at 12."""
    products = json.loads(PRODUCTS.read_text())
    sales = [product["sales"] for product in products]
    for _ in range(count):
        size, chance = 1, rng.random()
        while chance > math.exp(1 - PRODUCTS_PER_ORDER) and size < 12:
            size, chance = size + 1, chance * rng.random()
        chosen = {}
        while len(chosen) < size:
            [product] = rng.choices(products, sales)
            chosen[product["id"]] = product["locations"][0]
        yield list(chosen.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=5000)
    args = parser.parse_args()

    store = store_map()
    orders = list(random_orders(random.Random(1), args.orders))
    drives = {"As listed": [], "Nearest shelf next": [], "Shortest possible": []}
    planning = []
    for codes in orders:
        stops = list(dict.fromkeys(store["shelves"][code] for code in codes))
        started = time.perf_counter()
        _, way = plan_route(codes)
        planning.append((time.perf_counter() - started) * 1000)
        drives["As listed"].append(listed(stops) * store["cellMetres"])
        drives["Nearest shelf next"].append(metres(way))
        drives["Shortest possible"].append(shortest(stops) * store["cellMetres"])

    print(f"{len(orders)} orders, {statistics.mean(map(len, orders)):.2f} products each on average")
    usual = statistics.mean(drives["As listed"])
    for rule, driven in drives.items():
        average = statistics.mean(driven)
        print(f"{rule:20} {average:6.1f} m an order, {1 - average / usual:6.1%} saved")
    pairs = zip(drives["Nearest shelf next"], drives["Shortest possible"], strict=True)
    extra = [nearest - best for nearest, best in pairs]
    print(f"Nearest was also the shortest for {sum(e < 0.01 for e in extra) / len(extra):.0%}")
    print(f"At worst, nearest was {max(extra):.1f} m longer")
    planning.sort()
    print(
        f"Planning one route: {statistics.median(planning):.1f} ms typical, "
        f"{planning[int(len(planning) * 0.95)]:.1f} ms for the slowest 5%"
    )


if __name__ == "__main__":
    main()
