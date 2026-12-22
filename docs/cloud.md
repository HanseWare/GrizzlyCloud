# CC3200 cloud routing

GrizzlyCloud is local by default. The device listener loads a private TOML file only when `GRIZZLYCLOUD_UPSTREAM_CONFIG` is set. A route permits one verified speaker to use one HTTPS endpoint. The administrator can then narrow permissions per speaker. Leave forwarding disabled for local-only tests.

## Offline setup helper

Run `lab/upstream.py` from the checkout with an existing private directory. The following PowerShell example uses paths relative to that private directory and a deliberately reserved server name. Replace it with the HTTPS endpoint that you are authorized to use.

```powershell
$private = Read-Host "Private directory outside the project"
$config = Join-Path $private "upstream.toml"
& .\.venv\Scripts\python.exe -m lab.upstream `
  --cert (Join-Path $private "client.der") `
  --key (Join-Path $private "private.der") `
  --trust (Join-Path $private "ca.der") `
  --origin "https://audio.example.invalid" `
  --out $config
if ($LASTEXITCODE -ne 0) { throw "Route creation failed" }
$env:GRIZZLYCLOUD_UPSTREAM_CONFIG = $config
```

The helper checks the public certificates and file paths without contacting an endpoint or reading the key. It refuses to overwrite an existing destination. The generated file contains paths and a speaker pseudonym. Keep it private. The helper sets `start_disabled = true` and only permits V2 content and freshness for original-style tags. Review any existing saved profile permissions before launching the listener.

The device listener authenticates the incoming connection using its client certificate. Outgoing requests require independent possession of the matching device private key and authorization to use the remote service. GrizzlyCloud cannot derive that private key or the right to make external requests from a verified inbound session. The speaker pseudonym and tag header alone are insufficient.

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

* An existing local assignment takes priority, even when its local audio file is missing or damaged. A missing file does not authorize an upstream lookup. Remove a mapping only if remote lookup is intended.
* `all_tags = true` admits original-style UID prefixes `E00403`, equivalent to an rUID ending in `0304e0`. It does not imply ownership or prove that a tag is genuine. Explicit `ruids` can additionally allow individual 16-digit lowercase rUIDs outside that pattern. Keep custom tags off the list.
* An all-zero BD token suppresses forwarding for the tag on that speaker for the lifetime of the current listener. A freshness inventory carries no token. Before the token has been observed, only the configured UID and mapping filters are available. For strict privacy use an explicit allowlist.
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

### Freshness and playback

The service sends the entire filtered inventory within the accepted 128 KiB request bound. It sends an empty inventory to obtain settings when no eligible entries remain or V2 content is off. Only marks for submitted titles can affect the speaker. Remote settings are considered only when the profile allows upstream values. If the check fails, GrizzlyCloud retains its local settings and local marks. The final CC3200 response still caps the total at 32 marks so the response fits the observed device envelope.

A mark may invalidate the speaker's own cached copy. In the default cached mode a matching V2 request refreshes the corresponding cached title. An unexpired entry can still serve during network failure. A pending refresh is held in memory until a successful fetch or restart.

A cache miss forwards ordinary single ranges such as `bytes=4096-` and decimal audio IDs from `If-Range`. For HTTP 206 the relay checks the returned interval and length before streaming bytes. Partial replies never become cache entries. With `stream_content = false` a complete 200 reply must pass the local TAF checks before publication. Buffering and validating the full download can delay first playback. A failed transfer without a usable cache, malformed file or rejected upstream response returns 502.

Cache keys separate the client certificate, HTTPS origin, protocol version and tag. Cache lifetime is 1–604800 seconds, default 86400. In-scope unexpired cache hits rely on the verified speaker and local policy, without remote reauthorization. A missing route blocks access to old files. Use the [cache management endpoints](protocol.md#cache-maintenance) to remove them. Wildcard entries can appear unidentified after restart until that speaker requests the tag again.

### Direct TAF streaming

Set `stream_content = true` in the private route and restart the device listener to reduce the startup delay for large audio files. This is a per-route transport option. It grants no permissions and has no profile toggle. Local assignments, mTLS verification, tag filters, V1 system slot restrictions and the service switches still apply. The mode bypasses GrizzlyCloud's upstream audio cache for both V1 and V2. It creates no download, temporary audio file or cache entry. A previous cache stays on disk until removed. Direct mode has no offline fallback to that cache. The speaker can still use its own SD card.

For complete upstream HTTP 200 responses GrizzlyCloud parses the first 4096 bytes as a TAF header before sending anything. It derives the exact response length from the header and rejects mismatched upstream lengths or invalid metadata with 502. GrizzlyCloud then forwards the header and checks the Ogg page boundaries and initial Opus packets block by block. It computes the format's payload checksum while streaming and releases the final block only after the length, checksum and access checks succeed. A verified V2 transfer can update local title identification. HTTP 206 responses follow the existing interval and length checks. A partial interval cannot establish whole-file integrity.

**Earlier bytes may already have reached the speaker when a later block fails.** After HTTP 200 has begun, invalid audio, premature EOF, a read timeout or lost permission interrupts the connection. The speaker receives fewer bytes than advertised. GrizzlyCloud records `cloud.failed` for these upstream failures and closes the upstream response on a speaker disconnect. A completed server transfer does not prove that the speaker played the audio.

## Additional workflows

See [V3 profile permissions](v3.md) for generation-specific requests. See [local assignments and cache promotion](workflows.md) for file handling.

## Verification and references

The isolated tests in `tests/test_device_cloud.py` and `tests/test_device_upstream.py` use ephemeral certificates, loopback sockets and synthetic data on both mTLS connections. They cover separate profile switches, a 41-entry inventory, empty settings checks, local priority, alternative-tag exclusions, byte ranges, offline behavior and both high-impact opt-ins. A direct-mode test holds the last byte of a locally encoded TAF at the upstream socket until the device client has received the header and the first 4096 audio bytes. Additional tests exercise corrupt files and an early client disconnect. The OTA fixture is an inert byte sequence. No real cloud, device, private library or firmware was involved. Real upstream interoperability remains unverified.

Protocol references include the [pinned cloud handler](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler_cloud.c), [outbound request behavior](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/cloud_request.c), [CC3200 test profiles](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/tests/py/test_box_profiles.py), [RevvoX protocol notes](https://tonies-wiki.revvox.de/docs/wiki/general/protocol-analysis/) and [system audio layout](https://tonies-wiki.revvox.de/docs/wiki/general/internal-audio-files/). The V1 allowlist uses the documented folder and slot ranges. Other language packs and V3 devices are outside the verified scope.
