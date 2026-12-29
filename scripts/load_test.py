"""Send a rush of orders to the system on AWS, then check that nothing went wrong.

    PYTHONPATH=src .venv/bin/python scripts/load_test.py --rate 10 --seconds 60
    PYTHONPATH=src .venv/bin/python scripts/load_test.py --buyers 200

The first sends 10 orders a second for a minute. The second sends 200 orders at the same
moment, all for one product. Both reset the stock before they start. Stop the simulated robots first.
"""

import argparse
import json
import random
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.config import Config

import stack
from seed import PRODUCTS, seed
from store.topics import robot_topic

ROBOTS = 20
TRIP_SECONDS = 1  # much shorter than a real trip, so that a test does not take hours
POPULAR = 5  # how many products are wanted by half of the customers
SENT_TWICE = 0.1  # how many customers send the same order twice at the same moment
MAX_TRIES = 8
TRY_AGAIN = {stack.NO_ANSWER, 429, 500, 503}
DRAIN_SECONDS = 300


@dataclass
class Customer:
    items: dict
    sends: int = 1
    key: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class Reply:
    customer: Customer
    status: int
    order_id: str | None
    seconds: float  # from when the customer wanted to order until the final answer
    refusals: list


def rush(rng, product_ids, count):
    """Customers with 1 to 5 products. Half of them also want a popular one."""
    popular = rng.sample(product_ids, POPULAR)
    customers = []
    for _ in range(count):
        wanted = set(rng.sample(product_ids, rng.randint(1, 5)))
        if rng.random() < 0.5:
            wanted.add(rng.choice(popular))
        items = {product_id: rng.randint(1, 3) for product_id in wanted}
        customers.append(Customer(items, sends=2 if rng.random() < SENT_TWICE else 1))
    return customers


def send(customer, wanted_at):
    """Place one order like an app would: if the system is busy, wait and send it again."""
    body = {"items": [{"productId": p, "quantity": q} for p, q in customer.items.items()]}
    refusals = []
    for attempt in range(MAX_TRIES):
        status, answer = stack.call("POST", "/orders", body, {"Idempotency-Key": customer.key})
        if status not in TRY_AGAIN:
            break
        refusals.append(status)
        time.sleep(random.uniform(0, 0.2 * 2**attempt))
    return Reply(customer, status, answer.get("orderId"), time.time() - wanted_at, refusals)


def send_all(customers, rate):
    """Send orders on a fixed timetable, even if earlier ones are still waiting."""
    with ThreadPoolExecutor(400) as pool:
        start = time.time()
        waiting = []
        for number, customer in enumerate(customers):
            wanted_at = start + (number / rate if rate else 0)
            time.sleep(max(0, wanted_at - time.time()))
            waiting += [pool.submit(send, customer, wanted_at) for _ in range(customer.sends)]
        return [reply.result() for reply in waiting]


class PretendRobots:
    """Finish each order a moment after a robot gets it, so that robots become free again.

    They report through IoT Core like the simulated robots, but skip the driving.
    """

    def __init__(self, robots_table):
        self.table = robots_table
        self.session_id = int(time.time() * 1000)
        self.iot = boto3.client("iot-data", config=Config(max_pool_connections=ROBOTS))
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run)

    def __enter__(self):
        self.all_say("online", then={"IDLE", "BUSY"})  # an order may already be waiting
        self.thread.start()
        return self

    def __exit__(self, *error):
        self.stopped.set()
        self.thread.join()
        self.all_say("offline", then={"OFFLINE"})

    def say(self, robot_id, **event):
        payload = json.dumps({**event, "sessionId": self.session_id})
        self.iot.publish(topic=robot_topic(robot_id, "events"), qos=1, payload=payload)

    def all_say(self, event, then):
        for number in range(1, ROBOTS + 1):
            self.say(f"robot-{number}", type=event)
        for _ in range(100):
            if sum(robot["status"] in then for robot in read_all(self.table)) == ROBOTS:
                return
            time.sleep(0.2)
        print(f"Not every robot is {event}")

    def run(self):
        started = set()
        with ThreadPoolExecutor(ROBOTS) as pool:
            while not self.stopped.wait(0.1):
                for robot in read_all(self.table):
                    if robot["status"] != "BUSY":
                        continue
                    trip = (robot["orderId"], int(robot["trip"]))
                    if trip not in started:
                        started.add(trip)
                        pool.submit(self.finish, robot["robotId"], *trip)

    def finish(self, robot_id, order_id, trip):
        time.sleep(TRIP_SECONDS)
        self.say(robot_id, type="delivered", orderId=order_id, trip=trip)


def find_problems(replies, orders, stock_before, stock_after, robots, assignments):
    """Compare what customers were told with what the database says. All counts should be 0."""
    accepted = {reply.order_id for reply in replies if reply.status in (200, 201)}
    keys = {reply.customer.key for reply in replies if reply.status in (200, 201)}
    customers = {reply.customer.key for reply in replies}
    answered = {reply.customer.key for reply in replies if reply.status not in TRY_AGAIN}
    saved = {order["orderId"]: order for order in orders}
    sold = Counter()
    for order in orders:
        for item in order["items"]:
            sold[item["productId"]] += int(item["quantity"])
    return {
        "oversold items": sum(max(0, sold[p] - stock_before[p]) for p in sold),
        "products with the wrong stock left": sum(
            stock_after[p] != stock_before[p] - sold[p] for p in stock_before
        ),
        "accepted orders that are missing": len(accepted - saved.keys()),
        "orders nobody was told about": len(saved.keys() - accepted),
        "customers with two orders": len(accepted) - len(keys),
        "accepted orders that never finished": sum(
            order["status"] != "COMPLETED" for order in orders
        ),
        "extra robot assignments": assignments - len(orders),
        "robots still busy at the end": sum(robot["status"] == "BUSY" for robot in robots),
        "customers who gave up": len(customers - answered),
    }


def percentile(values, percent):
    return sorted(values)[min(len(values) - 1, int(len(values) * percent / 100))]


def timing(seconds):
    if not seconds:
        return "none"
    return ", ".join(
        [f"{name} {percentile(seconds, p):.2f} s" for name, p in (("p50", 50), ("p95", 95))]
        + [f"slowest {max(seconds):.2f} s"]
    )


def read_all(table, **options):
    items = []
    while True:
        page = table.scan(ConsistentRead=True, **options)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return items
        options["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def count_assignments(since_ms):
    """The worker logs one line per robot it assigns, so extra ones cannot hide."""
    pages = boto3.client("logs").get_paginator("filter_log_events")
    return sum(
        len(page["events"])
        for page in pages.paginate(
            logGroupName=stack.resource("Logs"),
            startTime=since_ms,
            filterPattern='"RobotsAssigned"',
        )
    )


class Run:
    """One test on AWS. Resets the stock and forgets the robots, then remembers where it started."""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb")
        names = stack.outputs()
        self.products = dynamodb.Table(names["ProductsTable"])
        self.orders = dynamodb.Table(names["OrdersTable"])
        self.robots = dynamodb.Table(names["RobotsTable"])
        seed(dynamodb, self.products.name, self.robots.name)
        self.stock_before = self.stock()
        self.product_ids = [product["id"] for product in json.loads(PRODUCTS.read_text())]
        # 5 seconds of slack, in case this computer's clock is ahead of the one on AWS.
        self.began = int(time.time() * 1000) - 5000

    def stock(self):
        return {item["id"]: int(item["stock"]) for item in read_all(self.products)}

    def saved_orders(self):
        return read_all(self.orders, FilterExpression=Attr("placedAt").gte(self.began))

    def wait_until_finished(self, replies):
        accepted = {reply.order_id for reply in replies if reply.status in (200, 201)}
        give_up = time.time() + DRAIN_SECONDS
        while time.time() < give_up:
            orders = self.saved_orders()
            if len(orders) >= len(accepted) and all(o["status"] == "COMPLETED" for o in orders):
                return
            time.sleep(1)

    def report(self, replies):
        """Print what happened, and return whether anything went wrong."""
        orders = self.saved_orders()
        # Log lines take a few seconds to become searchable.
        for _ in range(10):
            assignments = count_assignments(self.began)
            if assignments >= len(orders):
                break
            time.sleep(3)

        answers = Counter(reply.status for reply in replies)
        refusals = Counter(status for reply in replies for status in reply.refusals)
        waits = [int(o["assignedAt"] - o["placedAt"]) / 1000 for o in orders if "assignedAt" in o]
        print(f"\nRequests sent, with repeats: {len(replies) + sum(refusals.values())}")
        print(f"Final answers: {dict(sorted(answers.items()))}")
        print(f"Turned away: {dict(sorted(refusals.items())) or 'none'}")
        print(f"Orders saved: {len(orders)}")
        print(f"Customer waited: {timing([reply.seconds for reply in replies])}")
        print(f"Order waited for a robot: {timing(waits)}")
        print("\nProblems, which should all be 0")
        found = find_problems(
            replies, orders, self.stock_before, self.stock(), read_all(self.robots), assignments
        )
        for problem, count in found.items():
            print(f"  {count:4}  {problem}")
        return any(found.values())


def main():
    parser = argparse.ArgumentParser()
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument("--rate", type=float, help="orders a second")
    kind.add_argument("--buyers", type=int, help="people who want one product at the same moment")
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()

    run = Run()
    rng = random.Random(1)  # the same rush every time, so that runs can be compared
    if args.buyers:
        product_id = rng.choice(run.product_ids)
        left = run.stock_before[product_id]
        customers = [Customer({product_id: 1}) for _ in range(args.buyers)]
        print(f"{args.buyers} people want {product_id} at once. {left} are left.")
    else:
        customers = rush(rng, run.product_ids, round(args.rate * args.seconds))
        print(f"{len(customers)} customers, {args.rate:g} a second for {args.seconds} seconds")

    with PretendRobots(run.robots):
        replies = send_all(customers, args.rate)
        run.wait_until_finished(replies)
    raise SystemExit(run.report(replies))


if __name__ == "__main__":
    main()
