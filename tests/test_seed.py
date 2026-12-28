import boto3

from seed import seed
from store import config, robots


def test_loads_all_products_and_robots(stock_of):
    assert seed(boto3.resource("dynamodb"), "products", "robots", robots=3) == 500
    assert config.dynamodb().scan(TableName="products", Select="COUNT")["Count"] == 500
    assert stock_of("assam-tea") == 30
    assert sorted(robots.idle_robots()) == ["robot-1", "robot-2", "robot-3"]
