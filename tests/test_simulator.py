"""A whole trip, with a clock that jumps instead of waiting."""

import threading
from itertools import pairwise

import pytest
from simulator.robot import SECONDS_AT_PACKING, SECONDS_PER_PRODUCT, Robot

from store.route import metres, plan_route, store_map

STOPS, WAY = plan_route(["L0-A1-001-02-A", "L0-A1-009-01-A"])
TRIP_SECONDS = metres(WAY) + len(STOPS) * SECONDS_PER_PRODUCT + SECONDS_AT_PACKING


class FakeTime:
    now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        assert seconds >= 0
        self.now += seconds


class FakeLink:
    def __init__(self, time):
        self.time = time
        self.events = []
        self.positions = []

    def send(self, kind, **message):
        kept = self.events if kind == "events" else self.positions
        kept.append((self.time.now, message))

    def said(self):
        return [(message["type"], message.get("orderId")) for _, message in self.events]


@pytest.fixture
def time():
    return FakeTime()


@pytest.fixture
def link(time):
    return FakeLink(time)


def make(link, time, **options):
    return Robot("robot-1", link, clock=time.clock, sleep=time.sleep, **options)


def job(order_id, trip=1):
    return {"orderId": order_id, "trip": trip, "stops": STOPS}


def work(robot):
    """Do every job that has arrived."""
    while robot.do_next_job(wait=0):
        pass


def test_a_trip_takes_as_long_as_driving_and_picking(link, time):
    robot = make(link, time)
    robot.receive(job("ord-1"))
    work(robot)
    assert link.said() == [("accepted", "ord-1"), ("delivered", "ord-1")]
    assert time.now == pytest.approx(TRIP_SECONDS)
    assert robot.cell == store_map()["packing"]


def test_every_message_about_an_order_names_the_trip(link, time):
    robot = make(link, time)
    robot.receive(job("ord-1", trip=4))
    work(robot)
    messages = [message for _, message in link.events + link.positions]
    assert {(message["orderId"], message["trip"]) for message in messages} == {("ord-1", 4)}


def test_reports_its_place_every_second(link, time):
    robot = make(link, time)
    robot.receive(job("ord-1"))
    work(robot)
    times = [when for when, _ in link.positions]
    gaps = [later - earlier for earlier, later in pairwise(times)]
    assert len(times) == pytest.approx(TRIP_SECONDS, abs=3)
    assert max(gaps) == pytest.approx(1)
    # It never moves faster than it drives, so it did not jump.
    places = [(message["x"], message["y"]) for _, message in link.positions]
    for (x, y), (next_x, next_y) in pairwise(places):
        assert abs(next_x - x) + abs(next_y - y) <= 1.21
    doing = [message["doing"] for _, message in link.positions]
    assert list(dict.fromkeys(doing)) == ["driving", "picking", "returning", "packing", "waiting"]


def test_can_run_faster(link, time):
    robot = make(link, time, speed=10)
    robot.receive(job("ord-1"))
    work(robot)
    assert time.now == pytest.approx(TRIP_SECONDS / 10)


def test_the_same_job_twice_is_one_trip(link, time):
    robot = make(link, time)
    for order_id in ("ord-1", "ord-2", "ord-1"):
        robot.receive(job(order_id))
        work(robot)
    assert robot.delivered == 2


def test_the_same_order_on_a_new_trip_is_a_new_job(link, time):
    robot = make(link, time)
    for trip in (1, 2):
        robot.receive(job("ord-1", trip))
        work(robot)
    assert robot.delivered == 2


def test_a_new_job_means_the_old_one_was_taken_away(link, time):
    robot = make(link, time)
    robot.receive(job("ord-1"))
    report = robot.report

    def report_and_get_another_job():
        report()
        if time.now > 10:
            robot.receive(job("ord-2"))

    robot.report = report_and_get_another_job
    work(robot)
    assert link.said() == [("accepted", "ord-1"), ("accepted", "ord-2"), ("delivered", "ord-2")]


def test_says_hello_again_while_it_waits(link, time):
    robot = make(link, time)
    stopping = threading.Event()

    def nothing_arrives(wait):
        time.now += wait
        if time.now > 70:
            stopping.set()
        return False

    robot.do_next_job = nothing_arrives
    robot.run(stopping)
    hellos = [when for when, message in link.events if message["type"] == "online"]
    assert hellos == pytest.approx([0, 30, 60], abs=0.5)


def test_a_robot_that_reconnects_says_what_it_is_working_on(link, time):
    robot = make(link, time)
    robot.job = job("ord-1", trip=3)
    robot.say_hello()
    assert link.events == [(0, {"type": "online", "orderId": "ord-1", "trip": 3})]


def test_finishes_its_order_before_it_leaves(link, time):
    robot = make(link, time)
    stopping = threading.Event()
    stopping.set()
    robot.receive(job("ord-1"))  # arrives as the robot says goodbye
    robot.jobs.get = lambda timeout, get=robot.jobs.get: get(timeout=0)
    robot.run(stopping)
    assert link.said() == [
        ("online", None),
        ("offline", None),
        ("accepted", "ord-1"),
        ("delivered", "ord-1"),
        ("offline", None),
    ]
