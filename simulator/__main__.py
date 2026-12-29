"""Run simulated robots that take real orders from AWS.

    PYTHONPATH=src .venv/bin/python -m simulator --robots 5 --minutes 10

They stop by themselves when the time is up, or when you press Ctrl+C. Either way they
finish the orders they are working on first. Add --speed 10 to make everything 10 times
faster. Run only one of these at a time, because two robots cannot share a name.
"""

import argparse
import threading
import time

from simulator.link import Link
from simulator.robot import Robot


class Talkative(Link):
    """Also prints each event."""

    def send(self, kind, **message):
        super().send(kind, **message)
        if kind == "events":
            order = message.get("orderId", "")
            line = f"{time.strftime('%H:%M:%S')}  {self.robot_id:9} {message['type']:9} {order}\n"
            print(line, end="", flush=True)  # in one piece, because many robots talk at once


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--robots", type=int, default=5)
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--speed", type=float, default=1)
    args = parser.parse_args()

    stopping = threading.Event()
    robots = []
    for number in range(1, args.robots + 1):
        link = Talkative(f"robot-{number}")
        robot = Robot(link.robot_id, link, speed=args.speed)
        link.open(robot.receive)
        robots.append(robot)

    threads = [threading.Thread(target=robot.run, args=[stopping]) for robot in robots]
    for thread in threads:
        thread.start()
    try:
        stopping.wait(args.minutes * 60)
    except KeyboardInterrupt:
        pass
    print("Stopping. Robots with an order finish it first.")
    stopping.set()
    for thread in threads:
        thread.join()
    for robot in robots:
        robot.link.close()
    print(f"{sum(robot.delivered for robot in robots)} orders delivered")


if __name__ == "__main__":
    main()
