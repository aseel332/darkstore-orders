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
GOODBYE_SECONDS = 3  # events can overtake each other, so leave a gap around "offline"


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
        self.order_id = None
        self.known = set()
        self.reported = float("-inf")
        self.delivered = 0

    def receive(self, job):
        """Called by the link when a job arrives, whatever the robot is doing."""
        self.jobs.put(job)

    def run(self, stopping):
        """Work until told to stop, and finish the current order first."""
        self.link.send("events", type="online")
        self.report()
        while not stopping.is_set():
            self.do_next_job(wait=0.2)
        # An order can be assigned at the very moment the robot wants to leave.
        self.sleep(GOODBYE_SECONDS)
        self.link.send("events", type="offline")
        while self.do_next_job(wait=GOODBYE_SECONDS):
            self.sleep(GOODBYE_SECONDS)
            self.link.send("events", type="offline")

    def do_next_job(self, wait):
        """Returns whether there was one."""
        try:
            job = self.jobs.get(timeout=wait)
        except queue.Empty:
            return False
        # AWS may send the same job twice.
        if job["orderId"] not in self.known:
            self.known.add(job["orderId"])
            self.do(job)
        return True

    def do(self, job):
        self.order_id = job["orderId"]
        self.link.send("events", type="accepted", orderId=self.order_id)
        for shelf in job["stops"]:
            self.drive_to(store_map()["shelves"][shelf], "driving")
            self.doing = "picking"
            self.spend(SECONDS_PER_PRODUCT)
        self.drive_to(store_map()["packing"], "returning")
        self.doing = "packing"
        self.spend(SECONDS_AT_PACKING)
        self.link.send("events", type="delivered", orderId=self.order_id)
        self.delivered += 1
        self.order_id = None
        self.doing = "waiting"
        self.report()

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
        order = {"orderId": self.order_id} if self.order_id else {}
        self.link.send("position", x=x, y=y, doing=self.doing, **order)
