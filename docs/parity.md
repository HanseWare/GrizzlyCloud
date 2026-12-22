# Feature and protocol comparison

See the [administration and UI crosswalk](ui-crosswalk.md) for all 49 frontend route declarations and 137 reference option identifiers.

This is a functional crosswalk for the [reference route table at 7053f3f](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/server.c). The table covers all 52 literal admin paths and 14 literal device paths under the API and versioned prefixes. A route count is not a measure of completeness. Some important behavior, such as RTNL and audio framing, happens outside those routes. The Vue application uses the GrizzlyCloud API documented at [local OpenAPI](http://127.0.0.1:8787/docs). Existing clients that call TeddyCloud's admin API need adaptation.

**Local** means that the user workflow has a working local implementation. **Device** means that the wire path has been exercised with a desktop client. Use the [verification guide](verification.md) to check a build on its intended hardware. **Partial** identifies deliberate differences or missing behavior. **Open** and **Later** mean no equivalent today.

| Prefix | Reference suffixes | State | GrizzlyCloud behavior |
| --- | --- | --- | --- |
| `/api/auth/` | `login`, `logout`, `refresh-token`, `status` | Local | Login, status, explicit session rotation and logout. The account model and HTTP schemas are specific to GrizzlyCloud. |
| `/api/auth/` | `users/get`, `users/create`, `users/delete`, `users/updatePassword`, `enabled` | Partial | Authenticated administrators can list, add, remove and change passwords in Web login after reauthentication. Initial account file and login activation require operator setup. |
| `/api/` | `plugins/get` | Partial | [Installed ZIPs and sandboxed standalone extensions](plugins.md). General API-dependent plugins need adapters. |
| `/api/` | `fileDelete`, `fileMove`, `dirDelete`, `dirCreate`, `fileIndex`, `fileIndexV2` | Partial | Managed folders, nested moves, rename, delete, drag and drop, archive round trips and content downloads. No unrestricted host filesystem access. |
| `/api/` | `fileSetListened` | Local | Private resume and completion, plus a separate shared device mark. The optional automatic mark requires a playback start and an unambiguous matching audio ID for the same speaker, tag and assignment within 30 seconds. |
| `/api/` | `uploadCert`, `getFile/ca.der`, `getFile/c2.der` | Partial | [Public PEM and DER inspection and export](certificates.md), staging by generation, pairing diagnostics and enrollment. Protected setup supports one-time import of a matching server identity and enrollment of public speaker certificates. |
| `/api/` | `esp32/uploadFirmware`, `esp32/extractCerts`, `esp32/patchFirmware` | Later | ESP32 and firmware modification are outside the initial hardware target. |
| `/api/` | `fileUpload`, `fileEncode`, `pcmUpload`, `tafUpload` | Partial | [Audio jobs, PCM and WAV conversion](encoding.md), TAF imports and browser playback. No guarantee of streaming wire compatibility. |
| `/api/` | `stats`, `sse` | Local | Post-commit SSE, playback summaries, per-box activity and recent history. Metric definitions differ. |
| `/api/` | `toniesJsonSearch`, `toniesJsonUpdate`, `toniesJsonReload`, `toniesJson`, `tonieboxesJson` | Partial | [Figure catalog](catalog.md) with search, scheduled refresh, cover preload and matching plus [hardware catalog](box-models.md). |
| `/api/` | `toniesCustomJson`, `toniesCustomJsonUpsert`, `toniesCustomJsonDelete`, `toniesCustomJsonRename`, `tonieboxesCustomJson` | Partial | Figure and hardware catalog editing, custom artwork, assignments, exports and [personal model history](catalog-automation.md). Round-trip fidelity of arbitrary metadata is unverified. |
| `/api/` | `trigger` | Partial | Explicit job, event and cache actions. Managed server restart with administrator reauthentication and idle checks. |
| `/api/` | `getTagIndex`, `getTagInfo`, `getBoxes`, `assignUnknown` | Local | Index every rUID, inspect speakers and assign via search, drag and drop, Flex tag or the next newly discovered tag. Flag suspicious siblings for review. |
| `/api/` | `settings/getIndex`, `settings/get/`, `settings/set/`, `settings/reset/`, `settings/removeOverlay` | Partial | [Tiered preferences](settings.md) with inheritance and reset, runtime facts, seven CC3200 fields, local or upstream selection and next-poll status. See the [complete option index](ui-crosswalk.md#reference-option-index). |
| `/api/` | `migrateContent2Lib` | Partial | Additive ZIP import and preview with local TAF and library resolution plus model hints. Source system stays unchanged. |
| `/api/` | `cacheFlush`, `cacheStats` | Partial | Inspect, selectively clear or copy validated upstream cache entries to the managed library. Automatic copies are optional. |
| `/v1/` | `time`, `freshness-check`, `content` | Device | Local or authenticated upstream clock, merged freshness, all seven speaker fields, V1 system content, local priority and byte ranges. |
| `/v1/` | `claim`, `log`, `ota` | Device | Separate opt-ins for claim, log relay and OTA. Dual delivery controls with optional [pinned V1 storage and cache](firmware.md). |
| `/v1/` | `cloud-reset` | Device | Local empty acknowledgment or a separately double-enabled upstream reset request. No server-initiated reset. |
| `/v2/` | `content` | Device | Local downloads, validated private cache or optional direct relay, filtered original-style tags, explicit rUID lists and resume. |
| `/v3/` | `freshness-check`, `check-ota`, `ota`, `setup-status`, `chapter`, `content-meta` | Partial | [JSON freshness, setup, metadata, chapter ranges, OTA and opt-in per-box relay](v3.md) have synthetic ASGI tests. The dedicated V3 HTTPS endpoint has a loopback test. Real upstream and hardware behavior remain unverified. |

All eight CC3200 route families now have local handling and independently configured [upstream paths](cloud.md). The profile and upstream tests use a private TLS peer. Test downloaded and newly encoded audio separately. Vendor authentication, live OTA behavior and upstream account actions remain unverified.

## Additional acceptance criteria

| Workflow | Evidence | Still to check |
| --- | --- | --- |
| Alternate ISO15693 tag | High bits in each word, full byte reversal, RTNL word order, JSON strings, distinct directory siblings and warning on suspicious aliases | Check placement, removal and replacement with different tags |
| First boot and download | Local mutual TLS, time, OTA slots, freshness, content, resume, reconnect, negative cases and multiple box identities | Check full playback, interrupt a second transfer and verify resume on hardware |
| Playback and telemetry | Framed binary events, active tag, playback start/stop, charger and reported volume, 90-second activity timeout, per-box settings and access control | Verify applied settings and reported values on the device. No derived battery percentage |
| Library | FFmpeg, TAF validation and original-byte download, Ogg audio preview, cover art, images, jobs, ordered playlists and audiobooks | Physical chapter navigation and gap behavior |
| Radio | Controlled HTTPS MP3 source with in-browser live playback and bounded capture for offline use | Continuous speaker streaming, alternative protocols and source formats |
| Browser | DE/EN, dark/light, responsive navigation, real uploads, drag and drop, session login and restore on temporary libraries | Physical touch devices, long-running UI load and more browser engines |
| Integrations | MQTT state, availability, birth and discovery messages via loopback Mosquitto. Signed local webhook with redirect rejection | Independent broker and Home Assistant installation, entity lifecycle after reconfiguration |
| Data | SQLite upgrades, original library ZIP round trip, corruption and conflict tests, reference ZIP import | Full production library, unsupported sidecars, catalog licensing and deliberate handling of ambiguous duplicates |
| Delivery | Local Python checks, browser tests, Docker smoke commands, GitHub workflow | GitHub-hosted CI, release permissions, name and redistribution review, native ARM device |

## Release order

1. Confirm deployment isolation and rollback before any routing change. Repeat the [CC3200 acceptance procedure](protocol.md#hardware-acceptance) on the intended deployment with known-good audio and a fresh, recognizable encode. Investigate handshake failures without relaxing trust.
2. Exercise two simultaneous devices, a larger library, importer warnings, and offline operation on the target network. Compare telemetry with actual playback. Work through open media and upstream features before a production cutover.
3. Review the project name, rights, license, privacy and container notices. Keep the existing installation available until a deliberate switch.
4. Add protocol versions and hardware generations against independent fixtures. Keep firmware work separate from media-server releases.
