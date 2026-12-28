"""Plan how a robot drives: to every shelf of an order, then to the packing area.

The map is a grid of small floor squares, made by scripts/export_map.mjs. Robots move from
a square to one of the four next to it.
"""

import json
from collections import deque
from functools import cache
from pathlib import Path


@cache
def store_map():
    data = json.loads((Path(__file__).parent / "map.json").read_text())
    data["packing"] = tuple(data["packing"])
    data["charging"] = tuple(data["charging"])
    data["shelves"] = {code: tuple(cell) for code, cell in data["shelves"].items()}
    return data


def spread(floor, start):
    """Visit every square that can be reached, closest first, like water spreading out.

    Gives each square together with the one the water came from.
    """
    seen = {start}
    waiting = deque([(start, None)])
    while waiting:
        cell, came_from = waiting.popleft()
        yield cell, came_from
        column, row = cell
        for step in ((column + 1, row), (column - 1, row), (column, row + 1), (column, row - 1)):
            across, down = step
            inside = 0 <= down < len(floor) and 0 <= across < len(floor[down])
            if inside and floor[down][across] == "." and step not in seen:
                seen.add(step)
                waiting.append((step, cell))


def way_to_nearest(floor, start, goals):
    """The shortest way from start to whichever goal is closest, as a list of squares."""
    came_from = {}
    for cell, previous in spread(floor, start):
        came_from[cell] = previous
        if cell in goals:
            way = [cell]
            while way[-1] != start:
                way.append(came_from[way[-1]])
            return way[::-1]
    raise LookupError(f"No way from {start} to any of {sorted(goals)}")


def plan_route(shelves, start=None):
    """Always drive to the nearest shelf that is left, and finish at the packing area.

    Takes shelf codes. Returns them in the order to visit, and every square of the drive.
    """
    store = store_map()
    floor, packing = store["floor"], store["packing"]
    left = {}
    for code in shelves:
        left.setdefault(store["shelves"][code], []).append(code)

    way = [start or packing]
    order = []
    while left:
        way += way_to_nearest(floor, way[-1], left.keys())[1:]
        order += left.pop(way[-1])
    way += way_to_nearest(floor, way[-1], {packing})[1:]
    return order, way


def metres(way):
    return (len(way) - 1) * store_map()["cellMetres"]
