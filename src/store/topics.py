"""The channels that robots and AWS talk on. template.yaml uses the same names."""


def robot_topic(robot_id, kind):
    """Kinds: "jobs" to the robot, and "events" and "position" from it."""
    return f"store/1/robots/{robot_id}/{kind}"
