"""A robot's connection to AWS IoT Core: MQTT over a WebSocket, signed with your AWS sign-in."""

import json
from functools import cache

import boto3
from awscrt import auth, io, mqtt

from store.topics import robot_topic

KEEP_ALIVE_SECONDS = 30
PATIENCE_SECONDS = 30


@cache
def shared():
    """What every connection can share: network threads, encryption and where to connect."""
    threads = io.EventLoopGroup(1)
    bootstrap = io.ClientBootstrap(threads, io.DefaultHostResolver(threads))
    client = mqtt.Client(bootstrap, io.ClientTlsContext(io.TlsContextOptions()))
    endpoint = boto3.client("iot").describe_endpoint(endpointType="iot:Data-ATS")
    return client, endpoint["endpointAddress"]


@cache
def credentials():
    session = boto3.Session()

    def current():
        keys = session.get_credentials().get_frozen_credentials()
        return auth.AwsCredentials(keys.access_key, keys.secret_key, keys.token)

    return auth.AwsCredentialsProvider.new_delegate(current), session.region_name


def sign(transform_args, **details):
    """Sign the request that opens the connection, like every other request to AWS."""
    provider, region = credentials()
    config = auth.AwsSigningConfig(
        algorithm=auth.AwsSigningAlgorithm.V4,
        signature_type=auth.AwsSignatureType.HTTP_REQUEST_QUERY_PARAMS,
        credentials_provider=provider,
        region=region,
        service="iotdevicegateway",
        omit_session_token=True,
    )
    signing = auth.aws_sign_request(transform_args.http_request, config)
    signing.add_done_callback(lambda done: transform_args.set_done(done.exception()))


class Link:
    def __init__(self, robot_id):
        self.robot_id = robot_id
        client, endpoint = shared()
        self.connection = mqtt.Connection(
            client,
            endpoint,
            443,
            client_id=f"store-1-{robot_id}",
            clean_session=True,
            keep_alive_secs=KEEP_ALIVE_SECONDS,
            use_websockets=True,
            websocket_handshake_transform=sign,
            on_connection_resumed=self.resumed,
        )

    def open(self, on_job):
        """Connect, and call on_job with each job that arrives."""
        self.connection.connect().result(PATIENCE_SECONDS)

        def received(topic, payload, **details):
            on_job(json.loads(payload))

        subscribed, _ = self.connection.subscribe(
            robot_topic(self.robot_id, "jobs"), mqtt.QoS.AT_LEAST_ONCE, received
        )
        subscribed.result(PATIENCE_SECONDS)

    def resumed(self, connection, return_code, session_present, **details):
        # After a break AWS has forgotten what this robot listens to.
        if not session_present:
            connection.resubscribe_existing_topics()

    def send(self, kind, **message):
        """Wait until AWS has an event. A lost position does not matter: another one follows."""
        important = kind == "events"
        quality = mqtt.QoS.AT_LEAST_ONCE if important else mqtt.QoS.AT_MOST_ONCE
        sent, _ = self.connection.publish(
            robot_topic(self.robot_id, kind), json.dumps(message), quality
        )
        if important:
            sent.result(PATIENCE_SECONDS)

    def close(self):
        self.connection.disconnect().result(PATIENCE_SECONDS)
