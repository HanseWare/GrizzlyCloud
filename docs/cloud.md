# CC3200 cloud routing

GrizzlyCloud is local by default. The device listener loads a private TOML file only when `GRIZZLYCLOUD_UPSTREAM_CONFIG` is set. A route permits one verified speaker to use one HTTPS endpoint. The administrator can then narrow permissions per speaker. Leave forwarding disabled for local-only tests.

## Mixed local and original playback

Use a separate private folder per speaker. Prepare the speaker's own client certificate, its matching private key and the CA that authenticates the **original service**. A backup may contain both the speaker credentials and a separate server identity. The inbound server certificate, its private key and its signing CA cannot replace the three upstream files. Only use credentials and content you are authorized to use.

1. Complete [protected speaker setup](certificates.md) and play a local assignment first. Keep the upstream switch off. Mark custom figures **No-cloud** before the first sync, especially tags whose UID begins with `E00403`.
2. Create and check the route below. The helper uses `https://prod.de.tbs.toys` by default. A server must resolve this hostname independently of any DNS override used by the speaker.
3. Start the service with that route and review the **speaker profile**. Keep the existing local box settings. Allow V2 audio and freshness only, check the tag scope, then enable the cloud master switch and save. An existing saved policy can override the initial off state.
4. Request an authorized original title that is missing from the speaker's SD card, or [request one fresh download](#request-one-fresh-download) for an existing title. Check the content request, completed transfer and playback separately. Try a local tag again. It should play without an upstream lookup. A silent cache hit or SD playback alone cannot verify the route.
5. Turn off cloud access in the speaker profile to return to local assignments. This also cuts off access to the server's upstream cache. Removing the TOML mount and restarting the service removes access to the credentials.

### Create and check a route

The helper accepts DER or PEM files. It writes paths, a speaker pseudonym and permission limits to a new file, leaving existing files untouched. Keep this directory outside source control, the Docker build context and shared folders. Protect the unencrypted key. The creation step reads the public certificates and checks paths. The separate check loads the key and trust file, validates the client certificate lifetime and checks the match. Neither step contacts the cloud. Optional `--dns` resolves the official hostname and rejects non-public destinations. It cannot verify the remote certificate chain, account access or title availability.

Use repeated `--allow-ruid` options during creation to permit **only** listed original titles. Each value is the 16-character, byte-reversed hex identifier from the tag view. Without this option the file permits the broader `E00403` prefix filter. The generated policy enables only V2 audio and freshness and starts new profiles with the master switch off. Claim, firmware, telemetry and reset stay outside the allowed set.

#### Docker Compose

Start in the [quickstart](getting-started.md) directory with a built image. The example uses a POSIX shell. Set an absolute directory and change the three input filenames as needed. The container runs as UID and GID 10001. Give this account read access and directory traversal plus permission to create the TOML for the first command. Keep unrelated users out. Runtime mounts are read-only.

```sh
export GRIZZLYCLOUD_UPSTREAM_DIR=/absolute/private/route
docker compose run --rm --no-deps -T \
  -v "$GRIZZLYCLOUD_UPSTREAM_DIR:/setup" \
  --entrypoint /app/.venv/bin/python grizzlycloud \
  -m grizzlycloud.cloud_setup --cert /setup/client.der --key /setup/private.der \
  --trust /setup/ca.der --relative --out /setup/upstream.toml
```

For the first local check, bind the speaker port to loopback. Keep the project name and working directory unchanged to reuse the existing library volume.

```sh
export GRIZZLYCLOUD_SPEAKER_IP=127.0.0.1
export GRIZZLYCLOUD_SPEAKER_PORT=18443
export COMPOSE_FILE=compose.yaml:compose.cloud.yaml
docker compose config --quiet
docker compose run --rm --no-deps -T --entrypoint /app/.venv/bin/python \
  grizzlycloud -m grizzlycloud.cloud_setup --check /run/grizzlycloud/upstream.toml
docker compose up -d --wait --wait-timeout 120
```

The overlay maps the speaker port to container port 8443. Administration stays on loopback. Use [temporary protected setup](getting-started.md) or an [administrator account](admin-access.md) to enroll the speaker and enable its listener on `0.0.0.0` port `8443` **inside the container**. Keep both Compose files selected for these commands. A healthy web service alone does not mean the speaker port is active.

For a real device, choose the dedicated host address on the trusted speaker network and change the host port to 443. Ensure the address and port are free and reachable only from the intended network. Run `docker compose up -d --wait` again. The overlay does not change DNS, firewall rules or other services. To remove the overlay, stop the service, unset `COMPOSE_FILE` and recreate the original stack. Keep the library volume.

#### Native PowerShell

```powershell
$private = Read-Host "Private directory outside the project"
$config = Join-Path $private "upstream.toml"
uv run --frozen python -m grizzlycloud.cloud_setup `
  --cert (Join-Path $private "client.der") `
  --key (Join-Path $private "private.der") `
  --trust (Join-Path $private "ca.der") `
  --relative --out $config
if ($LASTEXITCODE -ne 0) { throw "Route creation failed" }
uv run --frozen python -m grizzlycloud.cloud_setup --check $config --dns
if ($LASTEXITCODE -ne 0) { throw "Route check failed" }
$env:GRIZZLYCLOUD_UPSTREAM_CONFIG = $config
```

Restart GrizzlyCloud in this environment. For an existing file skip creation and run the check directly. The previous `lab.upstream` command remains available in source checkouts.

## Configure an endpoint

Use a private directory outside the source tree and backups. Never paste key material or tag credentials into TOML. The following example uses a reserved hostname, a fictitious speaker pseudonym and synthetic paths.

```toml
[[route]]
box = "Box-000000000000"
origin = "https://audio.example.invalid"
cert = "speaker-chain.pem"
key = "speaker-key.pem"
trust = "upstream-ca.pem"
enabled = true
start_disabled = true

time = true
content_v1 = true
content_v2 = true
all_tags = true
ruids = []
claim = false
freshness = true
log = false
ota_check = false
ota_delivery = false
cloud_reset = false
cache_seconds = 86400
stream_content = false
progressive_cache = true
```

1. Provision the device listener and verify that the speaker shows up in GrizzlyCloud. Use its pseudonym for `box`. The client leaf in `cert` must match that device. Use its corresponding client key in `key`. These credentials are for the outgoing connection. The GrizzlyCloud server certificate and the CA signing key have no role in this file.
2. Select an HTTPS origin without a path, query, credentials or trailing slash. Ensure the server resolves it independently from the speaker's DNS overrides. If it resolves to GrizzlyCloud, requests may loop. The configured `trust` file must authenticate the upstream server. Hostname checks remain enabled.
3. Set `GRIZZLYCLOUD_UPSTREAM_CONFIG` to the TOML path and restart the device listener. Relative certificate and key paths resolve against the TOML directory. PEM and DER inputs are supported. The private key must be unencrypted. DER credentials are converted transiently for the Python TLS loader. Restrict filesystem access to the service account. No client credentials are added to the library database.
4. Review the speaker's cloud settings. Enable only the intended functions. To return to local operation, switch off cloud access in the speaker profile. To remove upstream access altogether, unset the environment variable and restart the listener.

The profile is tied to the verified client certificate. Another speaker cannot use its route or cached content. Multiple `[[route]]` entries for the same speaker must have identical origin, credentials, streaming mode, startup settings, lifetime and permissions. Only explicit tag lists may differ. Inconsistent entries prevent startup.

An admin-only preview can load the TOML defaults and limits without opening the configured certificate, key or trust file. This preview leaves the upstream transport disabled. Credential matching and TLS setup run when the device listener starts.

### Permissions and defaults

The TOML switches set the upper bounds for the admin API. `enabled` defaults to true for a configured route. `enabled = false` disables the route even if the profile requests otherwise. `start_disabled = true` only changes the initial default. An existing explicit profile setting takes precedence within the configured bounds.

Most switches default to false. A nonempty explicit `ruids` list enables V2 content by default for compatibility with earlier policies. Set `content_v2 = false` to override that behavior. `check_updates` is the legacy name for `freshness`. If both are present, `freshness` wins. **Firmware delivery and cloud reset require separate opt-ins in both TOML and the speaker profile.** Turning off the profile's main cloud switch clears these two profile permissions.

### Which tag information can leave the server?

* An existing local assignment takes priority, even when its local audio file is missing or damaged. A missing file does not authorize an upstream lookup.
* Assigning local audio to an `E00403` figure requires confirmation in the tag editor or Flex. API clients must send `nocloud: true` together with the new `media_id`. The server saves the assignment and block together. Unlinking the audio keeps the block. To restore original playback, remove the assignment and explicitly clear No-cloud. Speaker restrictions still apply.
* The Original label means at least one configured speaker can use the figure's original V2 source. It does not check network connectivity or verify ownership. The next-tag action skips all `E00403` figures.
* For a TeddyCloud import, a claimed `E00403` figure with `nocloud: false` can reference its own downloaded audio under `lib://by/audioID/<decimal>.taf` or `lib://audioID/<decimal>.taf`. When the filename matches the TAF audio ID, GrizzlyCloud imports the title into the library and leaves original playback selected. Other local bindings on that family are imported with No-cloud enabled.
* `all_tags = true` admits original-style UID prefixes `E00403`, equivalent to an rUID ending in `0304e0`. It does not imply ownership or prove that a tag is genuine. Explicit `ruids` can additionally allow individual 16-digit lowercase rUIDs outside that pattern. Keep custom tags off the list.
* The [RevvoX custom tag guide](https://tonies-wiki.revvox.de/docs/tools/teddycloud/usage/custom-tags/) also describes user-supplied SLIX-L tags starting with `E00403`. For strict filtering set `all_tags = false` and list only approved rUIDs in `ruids`. An alternative `E00401` tag stays excluded by default. Local assignments and No-cloud take priority over both kinds of permission. Use No-cloud on an unassigned private tag before its first inventory check.
* A verified speaker presenting an all-zero BD token on a V2 content request or claim causes a persistent block for that speaker and rUID. The block applies even on a local hit or with forwarding disabled. The database stores only the speaker pseudonym and rUID in `box_private_tags`. The pair survives restarts and operational snapshots independently of tag assignments. It prevents claim, remote content, upstream cache playback and inventory forwarding for that pair. It does not prevent local playback or change permissions for a different speaker. A freshness inventory carries no token. Until the first such observation, only mapping and configured policy can protect a private tag.
* Only claim and V2 content can send the tag's BD header. The service never persists it. The raw diagnostic log upload is a separate, sensitive opt-in. The log body may itself contain private information. Keep `log` off unless specifically required.
* The relay forwards a recognized CC3200 firmware User-Agent when present. It constructs request paths locally and does not forward arbitrary query strings, cookies, client-supplied host values or proxy credentials. Redirects and HTTP proxy environment settings are disabled.

## Device requests

| Switch | Device request | Behavior and fallback |
| --- | --- | --- |
| `time` | GET `/v1/time` | Accepts a ten-digit decimal timestamp. Falls back to the local Unix clock on failure. |
| `content_v1` | GET `/v1/content/{slot}` | Retrieves system audio without BD credentials. The upstream scope is limited to language folders 0–3 and slot numbers 0x00–0x18. Other values stay local. |
| `content_v2` | GET `/v2/content/{ruid}` | Resolves local music first, then an allowed private cache or authenticated upstream download. Unknown content is 404. A remote 410 maps to 404 to preserve the speaker's own cached copy. |
| `claim` | GET `/v1/claim/{ruid}` | May register a tag with the upstream account. The request uses the actual BD header. The local claim remains available and returns 204 even when upstream cannot be reached. |
| `freshness` | POST `/v1/freshness-check` | Rebuilds the protobuf inventory using only eligible UID/audio-ID pairs. The local response always uses the profile's selected settings policy. |
| `log` | POST `/v1/log` | Forwards the body once, bounded at 128 KiB. Returns a prompt local 200 even during an outage. Binary RTNL telemetry stays local. |
| `ota_check` | GET `/v1/ota/{slot}?cv={version}` | Queries slots 2–6 only on a device request with a decimal current version. Check-only mode closes the response without delivering an image and returns 304. |
| `ota_delivery` | Same OTA request | Requires `ota_check` and both delivery opt-ins. A successful response must have an explicit length up to 16 MiB, an accepted binary content type and no content encoding. By default the payload streams directly. Configuring [pinned firmware images](firmware.md) restricts the route to declared versions and enables optional local storage. Other responses fall back to 304 before delivery begins. A failed transfer after streaming starts can interrupt the update. |
| `cloud_reset` | POST `/v1/cloud-reset` | Disabled mode acknowledges locally with an empty JSON object. Enabled mode forwards only a device-originated empty POST without query parameters. Errors return 502. The relay never retries a reset itself. |

**Enabling firmware delivery can change installed device software. Enabling cloud reset can change the upstream account or speaker state.** Neither action runs at startup or as an admin probe. TLS authenticates the endpoint. GrizzlyCloud does not independently validate firmware signatures. A timeout does not establish whether an upstream reset took effect. Leave these switches off during routine media tests.

### Request one fresh download

Open the saved tag in **Tags**, expand the one-time download section and check the selected speaker and source. Save any assignment edits first. Request the download only when the replacement is reachable. The CC3200 may hide its current SD copy until it receives the new one. There is no remote file deletion command in this workflow.

1. Choose the speaker and request a new download. The request belongs only to that speaker and tag. Local assignments, including No-cloud assignments, use the local file. Original titles need an allowed V2 route. The action never enables forwarding.
2. With the figure removed and Wi-Fi available, hold one ear until the signal, wait for the LED to turn green, then put the figure back. See the [speaker sync instructions](https://support.tonies.com/hc/de/articles/29036498212754-Die-Toniebox-1-mit-mytonies-synchronisieren). The server can mark only tags in the reported inventory. A title already missing from the SD card can be requested directly.
3. Check for the V2 request and the completed transfer. During an explicit request the server bypasses its upstream cache, even during an outage. A complete HTTP 200 delivery clears the request. Partial transfers, disconnects and errors leave it pending. Confirm actual playback separately.

The request survives a service restart. Cancel it in the same tag editor to stop future marks and restore normal cache behavior. Cancellation cannot recall a response the speaker already received. Changing the assigned media or deleting the tag clears pending requests. Live mode, changed audio IDs and independent upstream marks can still trigger their own updates. See the [device protocol](protocol.md#one-time-downloads) for API details.

### Freshness and playback

The service sends the entire filtered inventory within the accepted 128 KiB request bound. It sends an empty inventory to obtain settings when no eligible entries remain or V2 content is off. Only marks for submitted titles can affect the speaker. Remote settings are considered only when the profile allows upstream values. If the check fails, GrizzlyCloud retains its local settings and local marks. The final CC3200 response still caps the total at 32 marks so the response fits the observed device envelope.

A mark may invalidate the speaker's own cached copy. In the default cached mode a matching V2 request refreshes the corresponding cached title. When that refresh encounters a connection failure, a timeout or HTTP 500, 502, 503 or 504, GrizzlyCloud checks the cached file again and may serve it while unexpired and permitted. An upstream 401, 403, 404 or 410 removes the corresponding server cache entry so a later outage cannot revive it. The device's own storage is independent. This automatic upstream refresh is held in memory until a successful fetch or restart. Explicit one-time requests take precedence and persist in the local database.

A cache miss forwards ordinary single ranges such as `bytes=4096-` and decimal audio IDs from `If-Range`. For HTTP 206 the relay checks the returned interval and length before streaming bytes. Partial replies never become cache entries. When both streaming options are off, a complete HTTP 200 response must pass local TAF checks before the speaker receives any bytes. This preserves the behavior of older configurations. Failures before response headers can return 502.

Cache keys separate the client certificate, HTTPS origin, protocol version and tag. Cache lifetime is 1–604800 seconds, default 86400. In-scope unexpired cache hits rely on the verified speaker and local policy, without remote reauthorization. A missing route blocks access to old files. Use the [cache management endpoints](protocol.md#cache-maintenance) to remove them. Wildcard entries can appear unidentified after restart until that speaker requests the tag again.

### Stream and cache

New helper-generated routes use `progressive_cache = true`. For an existing route, add the option inside its `[[route]]` block with `stream_content = false` and restart the listener. A full V2 download can begin playing after the TAF header check. GrizzlyCloud writes a temporary file while relaying audio and releases the final block only after validating the complete payload. It replaces the cache atomically on success. A disconnect or invalid stream discards the incomplete file and releases the per-title lock. A failure after headers results in a short transfer. The speaker may already have received some audio. V1 continues to use full buffering.

### Direct TAF streaming

Use `--stream` during creation or set `stream_content = true` and `progressive_cache = false` in the private route and restart the device listener to reduce the startup delay for large audio files. This is a per-route transport option. It grants no permissions and has no profile toggle. Local assignments, mTLS verification, tag filters, V1 system slot restrictions and the service switches still apply. The mode bypasses GrizzlyCloud's upstream audio cache for both V1 and V2. It creates no download, temporary audio file or cache entry. A previous cache stays on disk until removed. Direct mode has no offline fallback to that cache. The speaker can still use its own SD card.

For complete upstream HTTP 200 responses GrizzlyCloud parses the first 4096 bytes as a TAF header before sending anything. It derives the exact response length from the header and rejects mismatched upstream lengths or invalid metadata with 502. GrizzlyCloud then forwards the header and checks the Ogg page boundaries and initial Opus packets block by block. It computes the format's payload checksum while streaming and releases the final block only after the length, checksum and access checks succeed. A verified V2 transfer can update local title identification. HTTP 206 responses follow the existing interval and length checks. A partial interval cannot establish whole-file integrity.

**Earlier bytes may already have reached the speaker when a later block fails.** After HTTP 200 has begun, invalid audio, premature EOF, a read timeout or lost permission interrupts the connection. The speaker receives fewer bytes than advertised. GrizzlyCloud records `cloud.failed` for these upstream failures and closes the upstream response on a speaker disconnect. A completed server transfer does not prove that the speaker played the audio.

## Additional workflows

See [V3 profile permissions](v3.md) for generation-specific requests. See [local assignments and cache promotion](workflows.md) for file handling.

## Verification and references

Run `python -m pytest -q tests/test_mixed_tags.py` for the isolated CC3200 policy checks. Both HTTP sides use in-process ASGI transports and synthetic speaker identities. Tests cover progressive caching, range resume, disconnect cleanup, failed validation and retry, a high-bit alternative tag and its distinct sibling, prefix and explicit permissions, local and missing media, No-cloud, speaker-specific zero-token blocks across restarts, policy changes during a request, cache isolation, expiry, temporary failures and explicit upstream rejection.

The isolated tests in `tests/test_device_cloud.py` and `tests/test_device_upstream.py` use ephemeral certificates, loopback sockets and synthetic data on both mTLS connections. They cover separate profile switches, a 41-entry inventory, empty settings checks, local priority, alternative-tag exclusions, byte ranges, offline behavior and both high-impact opt-ins. Both the progressive and direct streaming tests hold the last byte of a locally encoded TAF at the upstream socket until the device client has received the header and the first 4096 audio bytes. The progressive test also checks that a staged file stays private until complete, resumes playback from the cache without another upstream request and denies access after the speaker policy changes. Additional tests exercise corrupt files and an early client disconnect. The OTA fixture is an inert byte sequence. No real cloud, device, private library or firmware was involved. Real upstream interoperability remains unverified.

Protocol references include the [pinned cloud handler](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler_cloud.c), [outbound request behavior](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/cloud_request.c), [CC3200 test profiles](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/tests/py/test_box_profiles.py), [RevvoX protocol notes](https://tonies-wiki.revvox.de/docs/wiki/general/protocol-analysis/) and [system audio layout](https://tonies-wiki.revvox.de/docs/wiki/general/internal-audio-files/). The V1 allowlist uses the documented folder and slot ranges. Other language packs and V3 devices are outside the verified scope.
