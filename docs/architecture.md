# Architecture and release gates

## Decision record

The MVP keeps one Python process, one event loop, one SQLite writer and two network boundaries. A shared service makes local audio, tag and event updates transactional without an external broker. The browser never supplies a device identity. A dedicated TLS listener authenticates clients before selecting a protocol. HTTP requests run through a device-only FastAPI app. Binary telemetry never passes through an HTTP parser. The device transport uses Uvicorn's H11 protocol class, so Uvicorn is constrained to one minor series. Re-run the socket tests before upgrading it.

| Location | Responsibility |
| --- | --- |
| `backend/grizzlycloud/__main__.py` | Lifetimes, private administration, static files and opt-in device settings |
| `api.py`, `service.py`, `migrations/` | Pydantic contracts, SSE, storage, schema upgrades and tag assignment |
| `tls.py`, `device.py`, `wire.py`, `uid.py` | Peer verification, framing, CC3200 requests, protobuf fields and lossless IDs |
| `taf.py`, `encode.py` | Validated TAF import, FFmpeg, Ogg packetization and checksums |
| `media_api.py`, `media_catalog.py`, `media_jobs.py`, `media_radio.py` | Cover art and metadata, compilations, background work, live radio and capture |
| `library_api.py`, `archive.py`, `progress.py` | History, figures, portable import and export, private resume positions |
| `figures*.py` | Community metadata, local edits, observed audio IDs and offline image cache |
| `boxes.py`, `box_api.py`, `device_cloud.py`, `device_upstream.py`, `device_cache.py` | Telemetry, profiles, opt-in upstream access and cache isolation |
| `accounts.py`, `integrations.py` | Optional local login, MQTT, discovery and signed webhooks |
| `frontend/src/` | Vue, Pinia, hash routing, DE/EN, Tailwind, local fonts and components |
| `backend/tests/`, `tests/`, `frontend/e2e/` | Library, protocol, socket and browser acceptance tests |

Core admin endpoints include `GET /api/state`, `GET /api/events`, `POST /api/media`, `PUT /api/tags/{ruid}` and `GET|HEAD /api/media/{media_id}/audio`. Events publish after commit. History retains up to 1,000 entries and snapshots include the latest 100. A client reloads the snapshot on reconnect. A box identifier is a short pseudonym derived from its verified leaf. Identifiers, media, logs and keys stay outside version control.

## Reference observations

The review targets the [pinned backend](https://github.com/toniebox-reverse-engineering/teddycloud/tree/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd), the [web frontend](https://github.com/toniebox-reverse-engineering/teddycloud_web/tree/00e5d233e7864853a1bcbfc1e759eb24595eb3dd), the [wiki](https://tonies-wiki.revvox.de/docs/wiki/general/protocol-analysis/) and [community notes](https://forum.revvox.de/t/release-notes-0-7-1/4299).

* `src/server.c` separates web and cloud routes. `handler_cloud.c` combines clock, firmware, claims, freshness, content, cache and optional upstream calls. GrizzlyCloud starts offline with explicitly assigned local content. Firmware delivery is disabled unless both the operator policy and the device profile explicitly permit it.
* `handler_rtnl.c` processes length-framed logs. Its signed low word can extend into the high word before the two are combined. `toniebox_state.c` maps observations to placement, removal and playback state. GrizzlyCloud decodes unsigned words, keeps observations separate from inferred state and transports identifiers as hex strings.
* `handler_api.c` resolves overlay-specific paths. Its [inner directory loop](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/handler_api.c#L5242-L5273) breaks after the first successful lookup. The [React client](https://github.com/toniebox-reverse-engineering/teddycloud_web/blob/00e5d233e7864853a1bcbfc1e759eb24595eb3dd/src/api/apis/TeddyCloudApi.ts#L61-L150) can merge overlay indices but cannot discover a sibling omitted from every response. GrizzlyCloud indexes the entire rUID. The ZIP importer indexes all matching siblings and flags possible legacy duplicates for review. Never automatically delete a suffix of eight F digits.
* `settings.c` separates global defaults, overlays and ephemeral state. GrizzlyCloud applies per-box overrides to listener defaults. The [wire field notes](protocol.md) distinguish mandatory profile data from inventory.
* [TAF notes](https://tonies-wiki.revvox.de/docs/wiki/general/audio-file-format/) and the [header schema](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/proto/toniebox.pb.taf-header.proto) describe the first 4096 bytes. Web playback skips that header. Speaker downloads include it. SHA-1 is a legacy media checksum. The library uses SHA-256 for file identity. The 32-bit audio ID has a separate cache role and may collide.
* Imported Ogg pages must fit within each block. The final block can be short. The default [encoding profile](encoding.md#bitrate-and-chapter-timing) uses 20 ms stereo Opus at 124.4 kbit/s. A full page holds 13 packets of 311 bytes plus lacing and a 27-byte header. Two headers and eleven packets fill the first payload block. Decode tests cover timing and seekable web output. Physical firmware validation remains open.

## Delivery and release status

The [comparison](parity.md) maps the pinned routes to the current implementation and remaining acceptance checks. [Operations](operations.md) covers opt-in integrations and the draft CI and registry workflow. Both device and upstream access are disabled by default. The portable ZIP is intentionally narrower than a private disaster recovery copy. The top-level SQLite schema uses Alembic. The boxes, media catalog and job subsystems also initialize their own auxiliary tables on startup. Consolidate schema ownership before a stable release.

## Provenance and legal review

The implementation uses independent Python and TypeScript, hand-described wire fields and synthetic tests. The reference source was inspected. This is not a formal clean-room process. No C code, generated bindings, frontend code, artwork, device data or reference media is required in the source tree.

* The [backend license](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/LICENSE) contains GPL version 2. Distribution of a derivative incorporating covered code can require GPL licensing of the combined work, notices, modification records and corresponding source under [sections 1–3](https://opensource.org/license/gpl-2.0). Review exact file terms before any reuse.
* No project-wide license grant was identified for the separate web frontend. [Public access alone does not grant reuse rights](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository). Do not assume the backend grant extends to the UI.
* EU interoperability analysis should distinguish observed behavior and file formats from protected expression. See [Directive 2009/24/EC](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32009L0024) and [C-406/10](https://curia.europa.eu/site/upload/docs/application/pdf/2012-05/cp120053en.pdf). Obtain legal review if the provenance of any component is uncertain.
* The [standalone converter](encoding.md#container-converter) runs as a subprocess with file input only. Each Linux image includes the [audio sources and licenses](https://github.com/HanseWare/GrizzlyCloud/blob/main/THIRD_PARTY_NOTICES.md#container-audio-converter). Review the complete image, including codecs, fonts and other dependencies, before redistribution. The frontend build emits `notices.txt`. A full binary distribution audit is pending. The project license applies to original work. It grants no rights to third-party names or assets.
