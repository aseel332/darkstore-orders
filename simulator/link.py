"""A robot's connection to AWS IoT Core: MQTT over a WebSocket, signed with your AWS sign-in."""

import json
import threading
import time
from functools import cache

import boto3
from awscrt import auth, io, mqtt
from awscrt.exceptions import AwsCrtError

from store.orders import now_ms
from store.topics import robot_topic

KEEP_ALIVE_SECONDS = 30
PATIENCE_SECONDS = 30
TRY_AGAIN_SECONDS = 2
MAX_TRIES = 10
NETWORK_TROUBLE = (AwsCrtError, TimeoutError)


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
    """Every connection is a new session with its own last will.

    The MQTT client can reconnect by itself, but it would keep the old last will. AWS could
    then not tell the goodbye of the old connection from one of the new connection.
    """

    def __init__(self, robot_id):
        self.robot_id = robot_id
        self.connection = None
        self.session_id = None
        self.closing = threading.Event()

    def open(self, on_job, on_return):
        """Connect. Calls on_job with each job, and on_return after a broken connection is back."""
        self.on_job = on_job
        self.on_return = on_return
        self.connect()

    def connect(self):
        client, endpoint = shared()
        session_id = now_ms()
        last_will = json.dumps({"type": "lost", "sessionId": session_id}).encode()
        connection = mqtt.Connection(
            client,
            endpoint,
            443,
            client_id=f"store-1-{self.robot_id}-{session_id}",
            clean_session=True,
            keep_alive_secs=KEEP_ALIVE_SECONDS,
            will=mqtt.Will(
                robot_topic(self.robot_id, "events"), mqtt.QoS.AT_LEAST_ONCE, last_will, False
            ),
            use_websockets=True,
            websocket_handshake_transform=sign,
            on_connection_interrupted=self.interrupted,
        )
        connection.connect().result(PATIENCE_SECONDS)
        subscribed, _ = connection.subscribe(
            robot_topic(self.robot_id, "jobs"),
            mqtt.QoS.AT_LEAST_ONCE,
            lambda topic, payload, **details: self.on_job(json.loads(payload)),
        )
        subscribed.result(PATIENCE_SECONDS)
        self.connection, self.session_id = connection, session_id

    def interrupted(self, connection, error, **details):
        # The network thread calls this and must not wait, so another thread does the work.
        threading.Thread(target=self.reconnect, args=[connection], daemon=True).start()

    def reconnect(self, broken):
        broken.disconnect()  # so that it does not come back by itself
        while not self.closing.is_set():
            try:
                self.connect()
            except NETWORK_TROUBLE:
                self.closing.wait(TRY_AGAIN_SECONDS)
            else:
                self.on_return()
                return

    def send(self, kind, **message):
        """Wait until AWS has an event. A lost position does not matter: another one follows."""
        if kind == "position":
            self.publish(kind, message, mqtt.QoS.AT_MOST_ONCE)
            return
        for _ in range(MAX_TRIES):
            try:
                event = {**message, "sessionId": self.session_id}
                self.publish(kind, event, mqtt.QoS.AT_LEAST_ONCE).result(PATIENCE_SECONDS)
                return
            except NETWORK_TROUBLE:
                time.sleep(TRY_AGAIN_SECONDS)  # a new connection may be on its way
        raise ConnectionError(f"{self.robot_id} could not tell AWS: {message}")

    def publish(self, kind, message, quality):
        sent, _ = self.connection.publish(
            robot_topic(self.robot_id, kind), json.dumps(message), quality
        )
        return sent

    def close(self):
        """Say goodbye properly, so that AWS throws the last will away."""
        self.closing.set()
        self.connection.disconnect().result(PATIENCE_SECONDS)
