"""Make robots fail on AWS in the middle of their orders, and time how long recovery takes.

    PYTHONPATH=src .venv/bin/python scripts/recovery_test.py crash
    PYTHONPATH=src .venv/bin/python scripts/recovery_test.py stuck
    PYTHONPATH=src .venv/bin/python scripts/recovery_test.py restart

crash    The robot programs are killed.
stuck    The robots stop moving, but their connections stay open. Once another robot has the
         order, they wake up, finish their old trip and claim that they delivered it.
restart  The programs freeze, and new ones start under the same names. The goodbyes of the
         old connections arrive later, and must not switch off the new robots.

Each robot is its own program, and 10 more robots are ready to take over. This takes 1 to 5
minutes. It resets the stock first. Stop the simulated robots before you run it.
"""

import argparse
import random
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import boto3

import stack
from load_test import Customer, Run, percentile, read_all, send_all

FAILING = 10
STAGGER_SECONDS = {"crash": 10, "stuck": 50, "restart": 5}
PATIENCE_SECONDS = 240
GOODBYE_ARRIVES_WITHIN = 80  # AWS notices a frozen connection after 45 seconds


class Program:
    """Simulated robots in a program of their own, so that it can be killed."""

    def __init__(self, first, robots=1, speed=1):
        self.number = first
        self.robot_id = f"robot-{first}"
        options = {"first": first, "robots": robots, "speed": speed, "minutes": 8}
        command = [sys.executable, "-m", "simulator"]
        for name, value in options.items():
            command += [f"--{name}", str(value)]
        self.process = subprocess.Popen(command, stdout=subprocess.DEVNULL)

    def signal(self, number):
        self.process.send_signal(number)

    def finish(self):
        """Ask the robots to finish their orders and leave."""
        self.process.terminate()
        try:
            self.process.wait(timeout=PATIENCE_SECONDS)
        except subprocess.TimeoutExpired:
            self.kill()

    def kill(self):
        self.process.kill()
        self.process.wait()


def wait_until(is_done, what):
    give_up = time.time() + PATIENCE_SECONDS
    while not is_done():
        if time.time() > give_up:
            raise TimeoutError(f"Waited too long for {what}")
        time.sleep(0.5)


class Orders:
    """Looks at the orders 4 times a second, and remembers when each one was rescued."""

    def __init__(self, table, order_ids):
        self.table = table
        self.order_ids = order_ids
        self.now = {}
        self.taken_back = {}
        self.picked_again = {}
        self.look()
        threading.Thread(target=self.keep_looking, daemon=True).start()

    def keep_looking(self):
        while True:
            time.sleep(0.25)
            self.look()

    def look(self):
        keys = {"Keys": [{"orderId": o} for o in self.order_ids], "ConsistentRead": True}
        found = boto3.resource("dynamodb").batch_get_item(RequestItems={self.table.name: keys})
        self.now = {order["orderId"]: order for order in found["Responses"][self.table.name]}
        for order_id, order in self.now.items():
            if "releasedAt" in order:
                self.taken_back.setdefault(order_id, time.time())
                if order["status"] in ("PICKING", "COMPLETED"):
                    self.picked_again.setdefault(order_id, time.time())

    def all_are(self, status):
        return all(order["status"] == status for order in self.now.values())


def count_ignored(kind, since_ms):
    """How many events of this kind the system ignored, according to its logs."""
    pages = boto3.client("logs").get_paginator("filter_log_events")
    found = pages.paginate(
        logGroupName=stack.resource("Logs"),
        startTime=since_ms,
        filterPattern='"Ignored an event"',
    )
    return sum(
        f"'type': '{kind}'" in event["message"] for page in found for event in page["events"]
    )


def show(what, seconds):
    middle, slowest = percentile(seconds, 50), max(seconds)
    print(f"{what}: fastest {min(seconds):.1f} s, middle {middle:.1f} s, slowest {slowest:.1f} s")


class Test:
    def __init__(self, how):
        self.how = how
        self.run = Run()
        self.began = time.time()
        # Stuck robots must wake up while the second robot is still working, so that one is slow.
        self.speed = 1 if how == "stuck" else 5
        self.failing = []
        self.others = []
        self.failed_at = {}
        self.switched_off = set()

    def say(self, text):
        print(f"{time.time() - self.began:5.0f} s  {text}", flush=True)

    def robots_that_are(self, status):
        return [r["robotId"] for r in read_all(self.run.robots) if r["status"] == status]

    def start(self):
        """Give 10 robots an order each, then start 10 more."""
        self.failing = [Program(number) for number in range(1, FAILING + 1)]
        wait_until(lambda: len(self.robots_that_are("IDLE")) == FAILING, "the first robots")
        # At least 3 products each, so that every trip is long enough to fail in the middle.
        customers = [
            Customer(dict.fromkeys(random.sample(self.run.product_ids, random.randint(3, 5)), 1))
            for _ in range(FAILING)
        ]
        replies = send_all(customers, rate=5)
        self.orders = Orders(self.run.orders, [reply.order_id for reply in replies])
        wait_until(lambda: self.orders.all_are("PICKING"), "every order to be picked")
        self.first_robot = {o["robotId"]: order_id for order_id, o in self.orders.now.items()}
        self.others = [Program(FAILING + 1, robots=FAILING, speed=self.speed)]
        wait_until(lambda: len(self.robots_that_are("IDLE")) == FAILING, "the other robots")
        self.say(f"{FAILING} robots are working on an order, and {FAILING} more are waiting")

    def fail(self, program):
        """Break one robot at a random moment."""
        time.sleep(random.uniform(0, STAGGER_SECONDS[self.how]))
        order_id = self.first_robot[program.robot_id]
        self.failed_at[order_id] = time.time()
        if self.how == "crash":
            program.signal(signal.SIGKILL)
        elif self.how == "stuck":
            program.signal(signal.SIGUSR1)
            wait_until(lambda: order_id in self.orders.picked_again, f"{order_id} to be rescued")
            program.signal(signal.SIGUSR1)
        else:
            program.signal(signal.SIGSTOP)
            self.others.append(Program(program.number, speed=self.speed))

    def recover(self):
        with ThreadPoolExecutor(FAILING) as pool:
            list(pool.map(self.fail, self.failing))
        wait_until(lambda: len(self.orders.picked_again) == FAILING, "every rescue")
        self.say("Every order has another robot")
        if self.how == "restart":
            self.wait_for_old_goodbyes()
        wait_until(lambda: self.orders.all_are("COMPLETED"), "every order to be completed")
        self.say("Every order is completed")
        if self.how == "stuck":
            wait_until(lambda: len(self.robots_that_are("IDLE")) == 2 * FAILING, "stuck robots")
            self.say("The robots that were stuck are back, and free for new orders")

    def wait_for_old_goodbyes(self):
        wait_until(lambda: not self.robots_that_are("OFFLINE"), "the new robots")
        while time.time() < max(self.failed_at.values()) + GOODBYE_ARRIVES_WITHIN:
            self.switched_off.update(self.robots_that_are("OFFLINE"))
            time.sleep(0.5)
        self.say("The goodbyes of the old connections have arrived")

    def report(self):
        """Print what happened, and return whether anything went wrong."""
        time.sleep(10)  # log lines take a few seconds to become searchable
        self.orders.look()
        after = self.orders.now
        print()
        for what, seen in {
            "From failure until the order was taken back": self.orders.taken_back,
            "From failure until another robot was picking": self.orders.picked_again,
        }.items():
            show(what, [seen[order_id] - when for order_id, when in self.failed_at.items()])
        for what, kind in {
            "Old claims of a delivery that were refused": "delivered",
            "Late goodbyes that were ignored": "lost",
        }.items():
            print(f"{what}: {count_ignored(kind, self.run.began)}")
        problems = {
            "orders that were not completed": FAILING
            - sum(order["status"] == "COMPLETED" for order in after.values()),
            "orders that did not take exactly 2 trips": sum(o["trip"] != 2 for o in after.values()),
            "new robots switched off by an old goodbye": len(self.switched_off),
        }
        if self.how != "restart":  # there, the new robot has the name of the old one
            problems["orders that the failed robot completed"] = sum(
                after[order_id]["robotId"] == robot_id
                for robot_id, order_id in self.first_robot.items()
            )
        print("\nProblems, which should all be 0")
        for problem, count in problems.items():
            print(f"  {count:4}  {problem}")
        return any(problems.values())

    def clean_up(self):
        with ThreadPoolExecutor(3 * FAILING) as pool:
            for program in self.failing:
                pool.submit(program.finish if self.how == "stuck" else program.kill)
            for program in self.others:
                pool.submit(program.finish)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("how", choices=STAGGER_SECONDS)
    test = Test(parser.parse_args().how)
    try:
        test.start()
        test.recover()
        failed = test.report()
    finally:
        test.clean_up()
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
