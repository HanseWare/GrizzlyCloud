# MQTT and Home Assistant

MQTT starts disabled. Open **Integrations** at `#/integrations` to configure the client. Use an existing broker or the optional local Mosquitto service below. GrizzlyCloud publishes telemetry. It accepts changes to speaker settings only after you enable `controls`, see [Change speaker settings](#change-speaker-settings).

## Optional local Mosquitto service

The base `compose.yaml` stays unchanged. The separate [Compose overlay](https://github.com/HanseWare/GrizzlyCloud/blob/main/compose.mqtt.yaml) adds the [mqtt profile](https://docs.docker.com/compose/how-tos/profiles/) and mounts a public trust certificate in GrizzlyCloud. The broker runs as UID/GID 1883 with a read-only filesystem, no Linux capabilities, password authentication, topic ACLs and TLS 1.2 or newer. It publishes only to IPv4 loopback on the host. Clients inside the Compose project can use `mqtt:8883`. There is no LAN listener on the host. Retained data is in memory and disappears when the broker stops.

1. Prepare a dedicated, access-restricted directory outside the repository. Set `GRIZZLYCLOUD_MQTT_DIR` to its absolute path in the shell that runs Compose. Put only the following files there. This directory is visible to the broker. Keep the CA signing key elsewhere.

   | File | Contents |
   | --- | --- |
   | `ca.crt` | PEM trust anchor for clients. GrizzlyCloud receives this file at `/library/mqtt-ca/broker.crt`. |
   | `server.crt` | PEM server certificate and intermediates. Include DNS name `mqtt` and IP address `127.0.0.1` in the subject alternative names for both use cases. |
   | `server.key` | Matching PEM private key readable by the broker service only. |
   | `passwords` | Mosquitto password hashes for `grizzlycloud` and `homeassistant`. |
2. Use [mosquitto_passwd](https://mosquitto.org/man/mosquitto_passwd-1.html) interactively with distinct passwords. The following commands are for a **new** file. The first command overwrites any existing password file. For rotation omit `-c`. Keep passwords out of command arguments, configuration files in the repository and shell history.

   ```sh
   mosquitto_passwd -c "$GRIZZLYCLOUD_MQTT_DIR/passwords" grizzlycloud
   mosquitto_passwd "$GRIZZLYCLOUD_MQTT_DIR/passwords" homeassistant
   ```

3. Grant the container user read access to the four files and directory traversal. Restrict key and password files to their owner. GrizzlyCloud runs as UID 10001 and also needs read access to the public `ca.crt`. Use a Docker installation that can bind-mount this directory. The overlay requires the public file even if you omit the profile. Use the base file alone when the local setup is absent.
4. Start from the project directory with the following command. Set `GRIZZLYCLOUD_MQTT_PORT` to select a different loopback port if needed. The container port remains 8883.

   ```sh
   docker compose -f compose.yaml -f compose.mqtt.yaml --profile mqtt up -d
   ```

5. In GrizzlyCloud enable MQTT, enter host `mqtt`, port `8883`, enable TLS, enter CA file `broker.crt`, username `grizzlycloud` and its password. Keep the topic prefix `grizzlycloud` for the supplied [ACL](https://github.com/HanseWare/GrizzlyCloud/blob/main/mqtt/acl). Enable Home Assistant Discovery and save.
6. In Home Assistant on the same host, connect to `127.0.0.1` on the published port with TLS, the public CA and the `homeassistant` account. Inside the same Docker network use `mqtt` on port 8883. A client on a different physical host needs a separately provisioned broker. The supplied ACL allows the Home Assistant account to read telemetry and discovery, write its birth status and send speaker settings. GrizzlyCloud ignores the settings while `controls` is off. The account cannot publish GrizzlyCloud events.
7. To stop the broker only, run `docker compose -f compose.yaml -f compose.mqtt.yaml --profile mqtt stop mqtt`. Disable the client in GrizzlyCloud if you no longer want reconnection attempts.

See the [Mosquitto configuration reference](https://mosquitto.org/man/mosquitto-conf-5.html) for the [listener and authorization settings](https://github.com/HanseWare/GrizzlyCloud/blob/main/mqtt/mosquitto.conf).

## Client settings

The existing `GET` and `PUT /api/integrations` use a complete object with `mqtt` and `webhook` sections. The following keys belong to `mqtt`. Read-only response fields include `mqtt.password_set`, `webhook.secret_set`, `status` and `mqtt_status`. Omit these when writing. An omitted or null password preserves the stored credential. An empty string clears it. Changing host, port, TLS mode, CA filename or username requires re-entry or explicit clearing of the stored password.

| Key | Behavior |
| --- | --- |
| `enabled`, `host`, `port` | Opt in to a TCP broker. The default port is 1883. Set 8883 explicitly for the local TLS profile. |
| `username`, `password` | Optional on external brokers. Required by the local profile. Passwords are write-only through the API. |
| `tls`, `tls_ca_file` | TLS verifies the chain and hostname. Leave the filename blank for system trust. Otherwise supply one PEM bundle named with a .pem or .crt suffix in the data directory's `mqtt-ca` subdirectory. This replaces system trust. Paths, links outside the directory and disabling verification are unsupported. |
| `topic` | Topic prefix, default `grizzlycloud`. Give each installation a distinct prefix and corresponding broker ACL. |
| `identification` | MQTT client ID. Blank preserves the generated `bear-<instance>` identity. Two simultaneous clients need different IDs. |
| `qos` | Null preserves QoS 0 for events and QoS 1 for state, discovery and availability. Choose 0, 1 or 2 to set a common QoS, including the birth subscription. |
| `retain_will` | Defaults to true for online status, the offline Last Will and graceful shutdown. False clears old retained availability and publishes live availability. Discovery and box state remain retained. |
| `disable_on_error` | False retries after 1, 2, 4, 8, 16 and then 30 seconds. True pauses after failure until a manual retry, saving settings or a service restart. |
| `discovery` | Publish retained [Home Assistant discovery](https://www.home-assistant.io/integrations/mqtt/) configurations and subscribe to `homeassistant/status`. |
| `controls` | Accept speaker settings over MQTT. Defaults to false. |
| `hass_name`, `hass_id` | Installation name and stable discovery ID. Defaults are GrizzlyCloud and `grizzlycloud_<instance>`. Changing the ID creates new entities. |

Use TLS with trusted brokers. Without TLS credentials and telemetry travel in clear text. Restrict access to `integrations.json`, which contains credentials, and to broker topics. Payloads can include names, device IDs, full tag IDs, settings and playback activity.

## Delivery and diagnostics

* `<topic>/availability` carries `online` or `offline`. The broker publishes the offline Last Will if the client drops unexpectedly.
* `<topic>/boxes/<box>/state` carries retained JSON snapshots. Discovery provides a connection sensor and per-box online, playback, title, volume, charging, duration and playback start sensors. `duration` is the length of the assigned title in seconds. `started_at` is the time of the last playback start and is null when nothing plays. The speaker does not report its position. A figure without a local title shows its catalog name. A Home Assistant `online` birth republishes discovery and state. A denied birth subscription appears as a warning.
* `<topic>/boxes/<box>/image` carries a retained JPEG of up to 480 pixels for the current tag. GrizzlyCloud prefers the picture of the tag, then the catalog figure, then the cover of the title. Catalog pictures follow the download setting of the catalog.
* `<topic>/events` carries non-retained JSON events. The bounded in-memory queue holds up to 32 events and drops the oldest on overflow. MQTT QoS applies to protocol delivery. Events have no durable replay or end-to-end delivery guarantee.
* With a live connection, removing a box, disabling discovery or changing discovery IDs triggers best-effort cleanup of obsolete retained records known to the publisher. After offline changes or switching brokers, check the old broker for stale retained topics. Disabling MQTT alone preserves offline entities.
* `mqtt_status` reports effective IDs, connection time, consecutive failures, a diagnostic code, next retry time and subscription denial. Use **Reconnect now** or `POST /api/integrations/mqtt/retry` while waiting after a failure. HTTP 202 queues a retry and 409 means the client is in another state.
* **Send test event** or `POST /api/integrations/test` sends a real event to every enabled integration. HTTP 202 means queued. Verify receipt at the intended destination.

## Change speaker settings

Enable **Allow speaker settings to be changed over MQTT** to add these entities to each speaker in Home Assistant. Every client with write access to the topics can change the values.

| Topic `<topic>/boxes/<box>/set/…` | Payload |
| --- | --- |
| `speaker`, `headphones` | `25 %`, `50 %`, `75 %` or `100 %` as the volume limit |
| `led` | `on`, `off` or `dimmed` |
| `skip`, `reverse` | `ON` or `OFF` |

GrizzlyCloud stores a valid value like a change in the web interface. The speaker applies it on its next sync. There is no topic to start, pause or skip playback. Retained commands, unknown speakers and other payloads are ignored. The entities are absent for speakers that keep the settings of the manufacturer's cloud. Turning the option off removes them.

An installation with its own copy of the ACL needs the new `image`, `select`, `switch` and `set` entries.

## Isolated verification

`pytest tests/test_mqtt_client.py` exchanges MQTT packets with ephemeral loopback peers. For the optional live profile test, preload `eclipse-mosquitto:2` locally and run `GRIZZLYCLOUD_TEST_MQTT_COMPOSE=1 pytest tests/test_mqtt_compose.py` in a POSIX shell. On PowerShell set `$env:GRIZZLYCLOUD_TEST_MQTT_COMPOSE = '1'` first. The test uses a unique project, temporary credentials, a short-lived certificate, an ephemeral loopback port and no image pulls. It checks anonymous rejection, topic permissions, TLS, discovery, birth, event delivery and offline publication. The browser test in `frontend/e2e/mqtt.spec.ts` uses simulated integration responses.
