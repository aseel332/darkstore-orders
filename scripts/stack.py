"""Find the deployed system and call its API with your AWS sign-in."""

import json
from functools import cache

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import HTTPClientError
from botocore.httpsession import URLLib3Session

STACK = "darkstore-orders"
NO_ANSWER = 0  # used in place of a status when the network fails


@cache
def outputs():
    """The names AWS gave to the tables, queues and API."""
    [found] = boto3.client("cloudformation").describe_stacks(StackName=STACK)["Stacks"]
    return {output["OutputKey"]: output["OutputValue"] for output in found["Outputs"]}


@cache
def resource(name):
    """The name AWS gave to anything in template.yaml."""
    found = boto3.client("cloudformation").describe_stack_resource(
        StackName=STACK, LogicalResourceId=name
    )
    return found["StackResourceDetail"]["PhysicalResourceId"]


@cache
def signer():
    session = boto3.Session()
    return SigV4Auth(session.get_credentials(), "execute-api", session.region_name)


@cache
def http():
    return URLLib3Session(max_pool_connections=400, timeout=30)


def call(method, path, body=None, headers=None):
    """Send one signed request and return (status, answer)."""
    data = None if body is None else json.dumps(body)
    request = AWSRequest(method, outputs()["ApiUrl"] + path, headers=headers or {}, data=data)
    signer().add_auth(request)
    try:
        response = http().send(request.prepare())
    except HTTPClientError:
        return NO_ANSWER, {}
    return response.status_code, json.loads(response.content)
