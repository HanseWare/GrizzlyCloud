# Toniebox 2 settings over an external MQTT broker

This optional Paho client answers settings requests for explicitly mapped speakers. It is independent of the MQTT telemetry integration. GrizzlyCloud starts no broker, opens no new listener and leaves the administration and device TLS services unchanged. Without `GRIZZLYCLOUD_BOX_MQTT`, the bridge is not loaded by the application entry point.

The topic layout follows the [reference handler](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/mqtt_server.c#L609-L642). Direct speaker compatibility has not been tested. The operator must supply an existing broker and separately arrange authenticated speaker access. The optional telemetry broker ACL in this repository does not grant these permissions.

## Private configuration

Point `GRIZZLYCLOUD_BOX_MQTT` at an absolute path to a private TOML file outside the repository. Keep the file separate from exports, restrict access to the service account and restart GrizzlyCloud after editing it. On POSIX, use an owner-only file such as mode 0600. On Windows, restrict the file's ACL. Symlinks and files larger than 64 KiB are rejected. The following values are fictional.

```toml
host = "broker.invalid"
port = 8883
username = "dedicated-settings-client"
password = "replace-with-a-private-broker-password"
# ca_file = "/private/broker-ca.pem"

[[bindings]]
box = "Box-0123456789ab"
topic_id = "example-speaker"
```

- The broker must support MQTT 5 on the bridge connection, TLS 1.2 or newer and a dedicated username/password. The client verifies the chain and hostname with [Python's TLS context](https://docs.python.org/3/library/ssl.html#ssl.create_default_context). Use the system roots or an absolute path to a public PEM CA bundle. Plaintext and disabled verification are unsupported.
- Each of 1–32 bindings maps one known GrizzlyCloud profile pseudonym to exactly one case-sensitive broker topic segment. Use the existing `Box-` alias with 12 lowercase hexadecimal digits. Never use a hardware ID as the alias. Topic IDs accept 1–64 ASCII letters, digits, colons, hyphens and underscores, beginning with a letter or digit. Duplicate aliases or equivalent topic IDs are rejected.
- Allow the bridge account to subscribe only to each exact `toniebox/{topic_id}/settings/request` and publish only to the matching `toniebox/{topic_id}/settings/desired`. Grant the reverse permissions only to the corresponding authenticated speaker. Deny wildcard, retained and cross-speaker writes. **The broker must enforce publisher identity.** A received message alone does not establish which client published it. Broker logs can contain raw device identifiers. Restrict their access separately.

## Delivery and limits

Each clean connection subscribes at QoS 1 with [MQTT 5 subscription options](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html#paho.mqtt.client.Client.subscribe) that suppress initial retained delivery and preserve the retain bit on live publications. The bridge waits for successful subscription acknowledgement of all configured topics. It discards retained messages, duplicates, unknown topics and payloads over 1 KiB. Request bytes are ignored. The client advertises an 8 KiB packet limit, accepts one request per binding per five seconds and bounds outstanding work at 32.

GrizzlyCloud evaluates `tb2.desired(service, box)` locally when handling each request. Unknown and blocked speakers produce no response. A reply is limited to 4 KiB, sent without retention at QoS 1 and given a ten-second MQTT expiry. Requests waiting over eight seconds are dropped. Settings from a broken connection are never queued for application replay. Failed connections retry with exponential delay up to 60 seconds.

Only a successful matching PUBACK creates the event `box.settings_published`. Its detail is the profile pseudonym. It does not update speaker presence or confirm that the speaker applied the settings. The bridge emits no request payloads, topic identifiers or credentials into the event history. Remove the environment variable and restart to disable it.

Run `python -m pytest -q tests/test_box_mqtt.py` for synthetic configuration, subscription, flow control, disabled profiles, acknowledgement and shutdown tests. The tests replace the Paho client and open no network listeners or broker connections.

The implementation currently publishes six desired fields. These include speaker and headphone limits, skipping permission and direction, age mode and light ring brightness. Each requested update includes a settings history timestamp. The age labels and partial-update behavior still require confirmation on hardware. See [settings transport](v3.md#settings-transport).

## Optional MQTT 5 loopback test

With a local Docker Engine and a cached `eclipse-mosquitto:2` image, set
`GRIZZLYCLOUD_TEST_BOX_MQTT=1` for one run of
`python -m pytest -q tests/test_box_mqtt_loopback.py`. This test is skipped by default.
It uses no operator configuration and pulls no image. A temporary Mosquitto container
publishes a random port on `127.0.0.1` only. Both clients verify the temporary TLS
certificate and use separate random passwords with complementary topic permissions.

The simulated speaker checks all six profile values, their timestamps, QoS and
message expiry. The test verifies that retained and oversized requests produce no
reply, a successful publish records a single pseudonymous event, and Mosquitto
reports no subscriber after shutdown. The fixture removes the container, credentials,
certificate and temporary library. A broker acknowledgement does not verify physical
device behavior.
