# CC3200 device protocol

The preview targets the original CC3200 speaker. An in-process request or a desktop TLS handshake alone cannot establish hardware compatibility.

## Connection layout

The admin API and UI stay on their own listener. The device endpoint must terminate mutual TLS directly and support clients that omit SNI. Give the endpoint its own address or route its TCP port intact. HTTP ingress cannot transport the binary telemetry stream.

* The speaker initiates separate connections for HTTPS and RTNL. After TLS and client verification, the first application byte distinguishes HTTP methods from a zero-prefixed RTNL frame.
* HTTP uses short replies with explicit lengths and keep-alive. Header names must keep conventional capitalization and `Connection: keep-alive` must be sent explicitly. A CC3200 dropped replies without these. `tests/test_device_wire.py` checks the raw bytes. The device ASGI app receives a trusted pseudonym via `scope["state"]["box_id"]`.
* RTNL is one-way. Each frame has a four-byte unsigned big-endian size followed by exactly that many protobuf bytes. Accept 1 through 65535 bytes. Separate frame boundaries from TLS records, including a split length or several complete frames in one read. Pass each payload alone to `record_rtnl`.
* Published CC3200 profiles report TLS 1.2, RSA certificates, a legacy CBC cipher selection and SHA-1 in the client CertificateVerify signature. Modern TLS providers reject this signature by default. The device listener explicitly permits it, see below. Confirm compatibility on the actual device in isolation before deploying. Keep trust checks and the admin TLS policy intact. The server certificate must chain to the authority trusted by the speaker. Verify the client independently. Keep credentials outside the source tree.

## CC3200 handshake evidence

The [RevvoX protocol notes](https://tonies-wiki.revvox.de/docs/wiki/general/protocol-analysis/) flag a compatibility issue with current OpenSSL. The [TeddyCloud profiles](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/tests/sim/profiles.py) include CC3200 firmware 3.1.0 BF2. They describe a client that advertises multiple algorithms but signs CertificateVerify with RSA PKCS#1 and SHA-1. [RFC 9155 section 5](https://datatracker.ietf.org/doc/html/rfc9155#section-5) requires rejecting this signature. The [TI socket API](https://software-dl.ti.com/ecs/cc31xx/APIs/public/cc31xx_simplelink/latest/html/group__socket.html) documents protocol, cipher and credential selection. It does not document a control for selecting the client handshake signature.

GrizzlyCloud deliberately deviates from that requirement on the device listener, because the speaker has no alternative. `server_context` sets OpenSSL security level 0 there, which also lifts OpenSSL's minimum strength checks for keys and certificate signatures. `_acceptable` in `tls.py` therefore rejects client certificates with RSA keys below 2048 bits or MD5 signatures. The listener offers TLS 1.2 only. The cipher list, the mandatory client certificate and the pinned device trust are unchanged. The admin listener and outgoing connections keep their defaults. Expose the device port only on a trusted local network. Do not remove this setting as a hardening measure: the CC3200 would fail again with WRONG_SIGNATURE_TYPE. `tests/test_legacy_signature.py` covers an accepted SHA-1 client and a rejected untrusted one.

The certificate issuer signature, the cipher suite name and the signature sent in CertificateVerify are distinct facts. The offline doctor validates files and assignments. A desktop TLS 1.2 rehearsal using ECDHE-RSA-AES128-SHA256 used RSA-PSS with SHA-256 in CertificateVerify. That test cannot establish CC3200 compatibility.

On supported CPython builds a read-only TLS message hook records the public signature scheme ID of an incoming CertificateVerify on its own connection. No signature bytes, traffic, keys, certificate subjects or endpoint addresses are stored by this hook. The hook does not participate in verification. A missing hook or an earlier failure leaves the scheme unknown. Inspect GET /api/device/diagnostics or the Devices page for the last accepted client scheme and the last rejection separately. A failed handshake is unauthenticated and is never attributed to a speaker identity. The values are process-local. A plain TCP disconnect may not produce an SSL error.

## HTTP exchanges

The table describes the default local policy. See [cloud routing](cloud.md) for per-speaker opt-ins and fallback behavior.

| Request | Successful reply | Local behavior |
| --- | --- | --- |
| GET `/v1/time` | 200, decimal Unix seconds | Marks the box seen. |
| GET `/v1/ota/{slot}?cv=…` | 304 | Offers no firmware. |
| POST `/v1/freshness-check` | 200, binary protobuf | Compares local assignments and sends device settings. |
| GET `/v1/content/{ruid}` | 200 or 206, TAF | Resolves existing mappings without discovering system slots as tags. |
| GET `/v2/content/{ruid}` | 200 or 206, TAF | Discovers a tag. Checks the syntax of the BD header only. |
| GET `/v1/claim/{ruid}` | 204 | Records the claim locally. |
| POST `/v1/log` | 200 | Drains and discards the body. |
| POST `/v1/cloud-reset` | 200 | Acknowledges an empty request locally without resetting anything. |

V2 content and V1 claim expect exactly one `Authorization` header containing uppercase `BD`, a space and 64 hexadecimal characters. GrizzlyCloud rejects malformed and duplicate credentials with 401. The reference handler can acknowledge a claim without a parsed token. This implementation deliberately checks the documented format before recording a claim. Client authorization relies on mTLS. Tag secrets are never persisted. Forwarding requires an explicit operator configuration. All enabled clients share the local library. Unknown content returns 404. Content responses include the complete TAF header on a full download. Resume requests can carry a byte range and a decimal audio ID in `If-Range`. A stale ID restarts with a full 200 response. The speaker gets 416 for ranges outside the file. A content-request event records selection, without asserting delivery or playback.

## ID conversion and inventory

Use eight bytes throughout, including leading zeroes. This synthetic example exercises the sign bit of **both** words.

| Representation | Hex |
| --- | --- |
| UID, canonical display | `DEADBEEFAB123456` |
| rUID, HTTP path and database key | `563412abefbeadde` |
| Protobuf fixed64 bytes, little-endian | `56 34 12 ab ef be ad de` |
| RTNL tag payload, low word first, each word big-endian | `ab 12 34 56 de ad be ef` |

Freshness requests use repeated field 1 submessages with fixed64 UID in field 1 and fixed32 audio ID in field 2. The response has one unpacked fixed64 field 1 per changed assignment. This preview marks any different ID regardless of ordering, ignores unknown tags and deduplicates results. The response budget is 305 bytes, allowing at most 32 changes with the standard settings (302 bytes). Longer int32 encodings reduce the available space for marks. A larger inventory may need several checks and downloads. A replacement with the same audio ID queues a one-time download for every known speaker, because the speaker cannot detect the change itself.

## One-time downloads

* `GET /api/tags/{ruid}/redownloads` returns the known speakers, the currently permitted source, a reason when unavailable and the pending flag. Use the byte-reversed 16-digit hex tag ID. An unknown tag or speaker returns 404.
* `PUT /api/tags/{ruid}/redownloads/{box_id}` requests a single transfer without a request body. Repeating the request while pending is idempotent. Missing media or a disallowed source returns 409. This action never changes the profile or its last-seen time.
* `DELETE /api/tags/{ruid}/redownloads/{box_id}` cancels future marks and cache bypass. Cancellation is also idempotent and remains available when the source becomes unavailable.

On the next CC3200 poll, eligible one-time marks take priority within the same 305-byte and 32-title limits. Duplicate entries count once. The request stays pending until GrizzlyCloud sends the complete HTTP 200 body for that speaker's matching V2 request. A 206 response or failed delivery cannot clear the request. An in-flight response from an earlier request cannot clear a new one. Local and upstream eligibility is checked again on use. A forced cloud fetch never substitutes a prior server cache entry on a temporary failure.

The events `redownload.queued`, `redownload.cancelled` and `redownload.sent` distinguish operator action from completed delivery. Playback needs separate RTNL or audible confirmation. The queue is operational state, deliberately omitted from portable snapshots. See [one-time download instructions](cloud.md#request-one-fresh-download).

## Speaker configuration and delivery

The CC3200 requests its settings by sending an inventory to `POST /v1/freshness-check`. Even an empty inventory must get a complete profile. A saved change does not cause an unsolicited connection to a speaker. Check the [wire schema](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/proto/toniebox.pb.freshness-check.fc-response.proto) and the [reference selection logic](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler.c#L586-L599).

| Required field | Profile key | Meaning |
| --- | --- | --- |
| 2 | `field2` | Undocumented, normally 7 |
| 3 | `speaker` | Speaker limit, 0 to 3 means 25%, 50%, 75%, 100% |
| 4 | `skip` | Enable track changes with a tap |
| 5 | `reverse` | Tap direction bit, sent without inversion |
| 6 | `field6` | Undocumented, normally 1 |
| 7 | `headphones` | Headphone limit with the same four steps |
| 8 | `led` | On, off or dimmed (0, 1, 2) |

**A freshness reply can change persistent speaker settings.** The default local profile uses 25% limits, skip enabled, standard direction and LED on. Listener flags change those defaults. Per-speaker overrides have priority. Leave the expert switch off unless a specific protocol test requires it. The admin API accepts unsigned 32-bit values for fields 2 and 6. The encoder converts their bit patterns to signed int32 before protobuf serialization.

With `override_cloud=true` (default), GrizzlyCloud supplies the local settings even when a remote freshness query is enabled. With `override_fields=true`, the local profile uses its two expert values. With `override_cloud=false`, a permitted and valid upstream reply supplies **all seven** fields, including volume limits. Missing, invalid or disallowed cloud settings fall back to the local profile. A local media assignment remains authoritative regardless of the settings source.

A public speaker certificate can seed a profile before first contact. The option `--profile-cert` reads a public leaf in DER or PEM format. Use `--profile-name` and the normal speaker settings flags for initial values. This creates a new profile only. Existing profiles are preserved. Enrollment grants no network trust. A prepared speaker appears offline with null last_seen until real activity is recorded. In admin-only mode GrizzlyCloud can display the configured TOML limits without opening the outgoing credentials.

## RTNL signals

A trace in outer field 2 carries its group in field 4, function in field 5 and payload in field 6. Group 15 functions 8627, 8630 and 8646 indicate valid, removed and invalid tags. The first eight bytes use the RTNL order above. Group 20 function 6803 and group 22 function 297 carry a little-endian audio ID. Group 27 function 8672 contains the volume level at offset 8. Outer field 3 carries an action, with field 2 values 1/2 for ear presses, 3/4 for knocks, 5/6 for tilts, 7/8 for the charger and 11/12/13 for starting, started and stopped. The adapter only persists recognized events and throttled presence updates. Background frames can emit `box.heartbeat` while a boot-time `/v1/time` resets the live readings. Playback actions carry no tag ID themselves.

The live state associates playback with the last valid tag seen on the same connection identity. A matching removal or an invalid-tag event clears the association. HTTP content requests alone never set the state to playing. A reported volume is the box's numeric level, independent of the configured maximum. A charger event gives no evidence of battery percentage. Live readings expire with inactivity and start unknown after server restart.

## Administration

* `GET /api/boxes` lists speakers observed by the service with effective settings and recent RTNL state. The device identifier is derived from the verified client certificate. A replacement certificate creates a new profile.
* `PATCH /api/boxes/{id}` accepts any subset of `name`, `speaker`, `headphones`, `skip`, `reverse`, `led`, `enabled`, `override_cloud`, `override_fields`, `field2`, `field6` and `cloud`. Only explicitly set values are written to the SQLite table `box_profiles`. Unknown speakers return 404. Changes emit `box.updated`. A disabled box loses active connections immediately and cannot start HTTP or RTNL sessions. Audio settings take effect at the next freshness check.
* `POST /api/boxes/{id}/sync` marks the next reply as pending. The server always includes the full profile on a valid poll. The summary in `sync` reports pending status, local, cloud or fallback source, UTC timestamp and actual serialized settings. A newer edit stays pending if an older delivery completes later. The status tracks HTTP send completion in the current process. The firmware does not acknowledge individual settings. Restarting clears the last-send observation and retains the profile.
* `GET /api/device/diagnostics` reports listener status, authenticated connections, access denials, request and frame counts, last negotiated TLS version and cipher, server certificate expiry and routing status. Counters live in the current process. The TLS stack terminates failed handshakes before the application sees them. A zero authenticated count cannot distinguish network failure from incompatible TLS or an untrusted certificate.

## Optional authenticated cloud routing

The [cloud guide](cloud.md) documents the per-speaker policy, endpoint behavior, privacy filters, cache lifetime and the additional permissions for firmware delivery and cloud reset. Unset `GRIZZLYCLOUD_UPSTREAM_CONFIG` to keep the device listener local. Binary RTNL remains local under every policy.

### Cache maintenance

`GET /api/cache` reports the number of completed files, their combined size in bytes and per-entry cache times. It accepts a single optional `ruid` query parameter. A file without an active route appears with null box, rUID and expiry because those values cannot be recovered from its filename. These entries are never served without a matching route.

`DELETE /api/cache?ruid=…` clears the specified tag across active routes and returns the remaining inventory. `DELETE /api/cache` removes all completed cache files, including unconfigured entries. Both leave the media library, assignments, profiles, other filenames and temporary downloads untouched. Malformed or duplicate filters return 422. A busy or inaccessible cache returns 409. A subsequent permitted V1 or V2 content request can populate the cache again. Both endpoints belong to the admin listener.

Use the server defaults action in the speaker editor or DELETE `/api/boxes/{box_id}/overrides` to clear the custom name and restore the listener settings. This action preserves a blocked speaker’s access restriction.

## Compatibility evidence and limits

The [CC3200 reference tests](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/tests/py/test_box_profiles.py#L154-L346) inform the following regression scenarios.

| Scenario | Local evidence | Open point |
| --- | --- | --- |
| Boot and keep-alive | Two loopback TLS 1.2 boots with time, OTA slots 4/5/2/6/3 and freshness over one connection, short response headers (at most 351 bytes) | The actual embedded TLS signature selection, trusted issuer and speaker clock remain device-specific. |
| Content and claims | Multiple V2 reads, 204 claims, reconnect and a 512-byte-offset resume using the decimal audio ID | A desktop client cannot establish that the speaker accepts, decodes and plays a given TAF. |
| Missing or replaced audio | Missing files, truncated files and removed mappings return 404. They never emit 410. A new audio ID triggers a freshness mark and restarts a stale resume. | A previously cached title with an unchanged audio ID may play until the next freshness check. A present file of the right size is assumed intact at request time. Run the offline integrity check before testing. |
| RTNL and fallback | Synthetic signed-bit regressions, split frame lengths, playback, volume, charger, motion, rejected frames and an HTTP log acknowledgment | No raw telemetry export, battery percentage or guarantee of precise play duration. A request or byte count alone does not establish playback. |
| External content | Ephemeral mutual TLS on both legs with redirects rejected, a malformed title rejected, filtered freshness and valid cache playback after the remote endpoint stops | Claim and log forwarding were tested only against a local mTLS peer. No vendor interoperability test. Loss of access to an expired or uncached title can prevent playback. |

The lifecycle test uses short synthetic packet data for byte-for-byte assertions. Separate conversion tests exercise real audio. OTA and cloud-reset routing tests use inert loopback responses. No firmware was installed, no device was reset and V3 APIs are outside this path. Deployment never changes client verification or TLS security levels to force a handshake.

## Hardware acceptance

1. Use `python -m lab.doctor --help` to select the local certificate, key, trust and library paths for read-only preflight. Run against a quiescent library. Uncheckpointed writes, invalid certificate chains or a damaged mapping can prevent an offline GO. The tool checks all assigned titles and basic file permissions without proving a real handshake or tag compatibility. Confirm the test listener is isolated and uses provisioned certificates. Preserve the existing production routing and record how to restore the box's previous settings.
2. Assign a known playable local TAF to a test tag. Use a new audio ID and an audibly distinct recording to rule out playback from cache.
3. Check clock, OTA and freshness traffic. A long ear press until blue pulsing can initiate a freshness check.
4. Present the tag. Correlate `tag.valid` with a successful download for the same rUID. Confirm the transferred bytes, the reported audio ID when available, `playback.started` and audible output. Remove the tag and verify the corresponding event.
5. Restore the original device route and verify normal service. Do not upload logs containing device IDs, authorization headers or certificates.

## Interoperability references

The adapter uses original Python code, independently defined protobuf descriptors and synthetic tests. No reference implementation, generated bindings, capture or private identifier is bundled.

* [RevvoX protocol notes](https://tonies-wiki.revvox.de/docs/wiki/general/protocol-analysis/) and [device troubleshooting](https://tonies-wiki.revvox.de/docs/tools/teddycloud/setup/test-troubleshooting/)
* [Community discussion of client authentication and SNI](https://forum.revvox.de/t/question-about-using-a-custom-ca-with-teddycloud/946)
* [Reference route table](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/server.c#L181-L195), [cloud responses](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler_cloud.c), [RTNL reader](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler_rtnl.c) and [event codes](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/include/handler_rtnl.h)
* [Wire formats](https://github.com/toniebox-reverse-engineering/teddycloud/tree/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/proto), [device settings](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/settings.c#L417-L424) and [captured profile observations](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/tests/sim/profiles.py#L113-L140)
