"""Break the worker on AWS while orders arrive, then fix it and recover every order.

    PYTHONPATH=src .venv/bin/python scripts/outage_test.py --orders 20

The worker loses the setting that tells it where the robots are, like after a bad update.
Each order then fails 3 times and moves to the dead-letter queue, which sets off an alarm.
The test puts the setting back and returns the orders to the normal queue.
Takes about 10 minutes, mostly waiting for the alarm. The setting is put back even if the test stops early.
"""

import argparse
import random
import time
from contextlib import contextmanager

import boto3

import stack
from load_test import PretendRobots, Run, rush, send_all

LOST_SETTING = "ROBOTS_TABLE"
PATIENCE_SECONDS = 600


@contextmanager
def broken_worker():
    lambdas = boto3.client("lambda")
    name = stack.resource("AssignRobot")
    settings = lambdas.get_function_configuration(FunctionName=name)["Environment"]["Variables"]

    def use(variables):
        lambdas.update_function_configuration(
            FunctionName=name, Environment={"Variables": variables}
        )
        lambdas.get_waiter("function_updated_v2").wait(FunctionName=name)

    try:
        use({key: value for key, value in settings.items() if key != LOST_SETTING})
        yield
    finally:
        use(settings)


def wait_until(is_done, what):
    started = time.time()
    while not is_done():
        if time.time() - started > PATIENCE_SECONDS:
            raise TimeoutError(what)
        time.sleep(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=20)
    args = parser.parse_args()

    sqs = boto3.client("sqs")
    dead_letters = stack.outputs()["DeadLetterQueueUrl"]
    alarm = stack.resource("FailedOrdersAlarm")

    def queue(attribute):
        answer = sqs.get_queue_attributes(QueueUrl=dead_letters, AttributeNames=[attribute])
        return answer["Attributes"][attribute]

    def alarm_state():
        [found] = boto3.client("cloudwatch").describe_alarms(AlarmNames=[alarm])["MetricAlarms"]
        return found["StateValue"]

    def failed():
        return int(queue("ApproximateNumberOfMessages"))

    if failed():
        raise SystemExit("The dead-letter queue already holds orders. Recover those first.")

    run = Run()
    clock = time.time()

    def say(text):
        print(f"{time.time() - clock:5.0f} s  {text}", flush=True)

    with broken_worker():
        say("The worker is broken")
        replies = send_all(rush(random.Random(1), run.product_ids, args.orders), rate=5)
        accepted = {reply.order_id for reply in replies if reply.status in (200, 201)}
        say(f"Customers have {len(accepted)} orders, and none has a robot")
        wait_until(lambda: failed() >= len(accepted), "orders in the dead-letter queue")
        say("All of them are in the dead-letter queue")
        wait_until(lambda: alarm_state() == "ALARM", "the alarm")
        say("The alarm is on")

    say("The worker is fixed")
    sqs.start_message_move_task(SourceArn=queue("QueueArn"))
    say("The orders are going back to the normal queue")
    with PretendRobots(run.robots):
        run.wait_until_finished(replies)
    say("Every order is finished")
    wait_until(lambda: alarm_state() == "OK", "the alarm to stop")
    say("The alarm is off")
    raise SystemExit(run.report(replies))


if __name__ == "__main__":
    main()
