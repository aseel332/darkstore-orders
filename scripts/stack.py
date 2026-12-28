"""Find the deployed system and call its API with your AWS sign-in."""

import json
from functools import cache

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.httpsession import URLLib3Session

STACK = "darkstore-orders"


@cache
def outputs():
    """The names AWS gave to the tables, queues and API."""
    [found] = boto3.client("cloudformation").describe_stacks(StackName=STACK)["Stacks"]
    return {output["OutputKey"]: output["OutputValue"] for output in found["Outputs"]}


@cache
def signer():
    session = boto3.Session()
    return SigV4Auth(session.get_credentials(), "execute-api", session.region_name)


@cache
def http():
    return URLLib3Session(max_pool_connections=50)


def call(method, path, body=None, headers=None):
    """Send one signed request and return (status, answer)."""
    data = None if body is None else json.dumps(body)
    request = AWSRequest(method, outputs()["ApiUrl"] + path, headers=headers or {}, data=data)
    signer().add_auth(request)
    response = http().send(request.prepare())
    return response.status_code, json.loads(response.content)
