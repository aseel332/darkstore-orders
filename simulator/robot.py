"""One robot: wait for a job, drive to every shelf, bring the crate to packing.

It knows nothing about AWS. It is given a link to talk through, and a clock, so that the
tests can run a whole trip in no time.
"""

import queue
import time

from store.route import store_map, way_to_nearest

WALKING_SPEED = 1.0  # metres a second
SECONDS_PER_PRODUCT = 8  # taking a product off its shelf
SECONDS_AT_PACKING = 20  # handing over the crate
REPORT_EVERY = 1  # seconds between positions
HELLO_EVERY = 30  # seconds between "I am still here" while it has nothing to do
GOODBYE_SECONDS = 3  # events can overtake each other, so leave a gap around "offline"


class OrderTakenAway(Exception):
    """AWS sent another order, so it has given up on this robot for the current one."""


class Robot:
    def __init__(self, robot_id, link, speed=1, clock=time.monotonic, sleep=time.sleep):
        self.robot_id = robot_id
        self.link = link
        self.speed = speed
        self.clock = clock
        self.sleep = sleep
        self.jobs = queue.Queue()
        self.cell = store_map()["packing"]
        self.doing = "waiting"
        self.job = None
        self.known = set()
        self.last_event = float("-inf")
        self.reported = float("-inf")
        self.delivered = 0

    def receive(self, job):
        """Called by the link when a job arrives, whatever the robot is doing."""
        # AWS may send the same job twice.
        trip = (job["orderId"], job["trip"])
        if trip not in self.known:
            self.known.add(trip)
            self.jobs.put(job)

    def tell(self, event, **details):
        self.link.send("events", type=event, **details)
        self.last_event = self.clock()

    def say_hello(self):
        """Also called by the link when it is back after a break, so mention the current trip."""
        self.tell("online", **self.trip())

    def trip(self):
        job = self.job  # another thread may ask while this one finishes the job
        return {"orderId": job["orderId"], "trip": job["trip"]} if job else {}

    def run(self, stopping):
        """Work until told to stop, and finish the current order first."""
        self.say_hello()
        self.report()
        while not stopping.is_set():
            # AWS may have given up on this robot while it was only slow. This brings it back.
            if self.clock() >= self.last_event + HELLO_EVERY:
                self.say_hello()
            self.do_next_job(wait=0.2)
        # An order can be assigned at the very moment the robot wants to leave.
        self.sleep(GOODBYE_SECONDS)
        self.tell("offline")
        while self.do_next_job(wait=GOODBYE_SECONDS):
            self.sleep(GOODBYE_SECONDS)
            self.tell("offline")

    def do_next_job(self, wait):
        """Returns whether there was one."""
        try:
            self.job = self.jobs.get(timeout=wait)
        except queue.Empty:
            return False
        try:
            self.do(self.job)
            self.tell("delivered", **self.trip())
            self.delivered += 1
        except OrderTakenAway:
            pass
        self.doing = "waiting"
        # Still names the trip, so the watchdog knows it was alive while "delivered" is on its way.
        self.report()
        self.job = None
        return True

    def do(self, job):
        self.tell("accepted", **self.trip())
        for shelf in job["stops"]:
            self.drive_to(store_map()["shelves"][shelf], "driving")
            self.doing = "picking"
            self.spend(SECONDS_PER_PRODUCT)
        self.drive_to(store_map()["packing"], "returning")
        self.doing = "packing"
        self.spend(SECONDS_AT_PACKING)

    def drive_to(self, goal, doing):
        self.doing = doing
        store = store_map()
        for cell in way_to_nearest(store["floor"], self.cell, {goal})[1:]:
            self.spend(store["cellMetres"] / WALKING_SPEED)
            self.cell = cell

    def spend(self, seconds):
        """Let time pass, and report the position whenever a report is due."""
        until = self.clock() + seconds / self.speed
        while True:
            if not self.jobs.empty():
                raise OrderTakenAway
            now = self.clock()
            # Compare with the same sum that we sleep until. Written any other way, rounding
            # can leave the clock a hair short of it forever.
            if now >= self.reported + REPORT_EVERY:
                self.report()
            if now >= until:
                return
            self.sleep(min(until, self.reported + REPORT_EVERY) - now)

    def report(self):
        self.reported = self.clock()
        metres = store_map()["cellMetres"]
        x, y = [round((square + 0.5) * metres, 1) for square in self.cell]
        self.link.send("position", x=x, y=y, doing=self.doing, **self.trip())
