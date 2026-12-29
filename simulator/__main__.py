"""Run simulated robots that take real orders from AWS.

    PYTHONPATH=src .venv/bin/python -m simulator --robots 5 --minutes 10

They stop by themselves when the time is up, or when you press Ctrl+C. Either way they
finish the orders they are working on first. Add --speed 10 to make everything 10 times
faster. To run two of these at once, give the second one other names, such as --first 6.

To see what happens when robots fail in the middle of an order:

    kill -9 PID       the program crashes
    kill -USR1 PID    the robots get stuck but stay connected, and the same again frees them
"""

import argparse
import os
import signal
import threading
import time

from simulator.link import Link
from simulator.robot import Robot


class Talkative(Link):
    """Also prints each event."""

    def send(self, kind, **message):
        super().send(kind, **message)
        if kind == "events":
            order = f"{message['orderId']} trip {message['trip']}" if "trip" in message else ""
            line = f"{time.strftime('%H:%M:%S')}  {self.robot_id:9} {message['type']:9} {order}\n"
            print(line, end="", flush=True)  # in one piece, because many robots talk at once


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--robots", type=int, default=5)
    parser.add_argument("--first", type=int, default=1, help="number of the first robot")
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--speed", type=float, default=1)
    args = parser.parse_args()

    stopping = threading.Event()
    for ask_to_stop in (signal.SIGINT, signal.SIGTERM):
        signal.signal(ask_to_stop, lambda *_: stopping.set())
    moving = threading.Event()
    moving.set()
    signal.signal(signal.SIGUSR1, lambda *_: moving.clear() if moving.is_set() else moving.set())

    def sleep(seconds):
        time.sleep(seconds)
        moving.wait()  # a stuck robot never gets past this, but its connection lives on

    robots = []
    for number in range(args.first, args.first + args.robots):
        link = Talkative(f"robot-{number}")
        robot = Robot(link.robot_id, link, speed=args.speed, sleep=sleep)
        link.open(on_job=robot.receive, on_return=robot.say_hello)
        robots.append(robot)
    print(f"{args.robots} robots connected. PID {os.getpid()}", flush=True)

    threads = [threading.Thread(target=robot.run, args=[stopping]) for robot in robots]
    for thread in threads:
        thread.start()
    stopping.wait(args.minutes * 60)
    print("Stopping. Robots with an order finish it first.", flush=True)
    stopping.set()
    for thread in threads:
        thread.join()
    for robot in robots:
        robot.link.close()
    print(f"{sum(robot.delivered for robot in robots)} trips finished")


if __name__ == "__main__":
    main()
