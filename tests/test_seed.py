import boto3

from seed import seed
from store import config, robots


def test_loads_all_products_and_forgets_robots(stock_of, add_robot):
    add_robot("robot-1")
    assert seed(boto3.resource("dynamodb"), "products", "robots") == 500
    assert config.dynamodb().scan(TableName="products", Select="COUNT")["Count"] == 500
    assert stock_of("assam-tea") == 30
    assert robots.idle_robots() == []
