# Operating a local library

## Administrator access

By default only the local machine can open the web interface. All local processes can reach a loopback service. Use a private data directory with restrictive permissions. Use one process per library. To require a login, create an accounts file outside the source and build contexts, then start with that explicit file.

```sh
uv run --frozen python -m grizzlycloud.accounts "$ACCOUNTS" set listener
uv run --frozen python -m grizzlycloud.accounts "$ACCOUNTS" list
uv run --frozen python -m grizzlycloud --accounts "$ACCOUNTS"
```

The interactive set command adds or updates an administrator. Use the remove command with a username to remove any account except the last. Restart to apply changes and invalidate old sessions. An explicitly missing or malformed file prevents startup. Every administrator can change the entire shared library and integration destinations. Account names select individual browser listening positions. Reusing an account name also reuses those positions. Device settings and history remain shared.

The server uses [argon2-cffi](https://argon2-cffi.readthedocs.io/en/stable/api.html) password hashes and up to 64 in-memory sessions. Each lasts up to twelve hours. Login accepts form data with username and password. Sign out via POST to `/api/auth/logout`. Browser cookies are HttpOnly and SameSite Strict. The CLI serves HTTP on loopback. Keep the loopback binding and host checks. This login does not provide a public HTTPS deployment. Consult the [session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) before considering external administration.

## Backups and migration

For encrypted offline recovery to a new directory, see [operational snapshots](snapshot.md). The web ZIP can also merge into an existing library. It preserves the folder tree and tag flags when present.

* Use the read-only library check in the backup view before exporting. It verifies audio digests, TAF metadata and covers, and flags suspected UID duplicates, broken assignments and shared audio IDs. Avoid concurrent edits during a scan. The server verifies asset hashes again as it writes the ZIP.
* Download `GET /api/backup` to take a portable snapshot of the titles, editable metadata, covers, tag assignments, tag pictures, personal figure metadata, edits, manual links and uploaded figure covers. Personal JSON including encoded images has a separate limit of 128 MiB. The ZIP is unencrypted and contains full tag IDs and audio. Keep it private. Hard links pin immutable library files while packaging where supported. Other filesystems may hold the write lock during packaging.
* Submit the ZIP as multipart field `file` to `POST /api/restore`. The default preview stages and validates the data, reports additions, conflicts and warnings, then discards staging. Repeat with `?preview=false` to merge the missing records. Existing media and tag assignments win. A completely empty target is appropriate for a full library restore. A figures count refers to the number of personal entries, links, overrides and covers in the archive. Existing local changes win on merge. The import does not repair missing files behind existing database rows.
* For TeddyCloud, package the needed `content/` and `library/` trees in a private ZIP. To transfer [custom figures and pictures](catalog.md#offline-migration-of-custom-figures), add `config/tonies.custom.json` and `data/www/custom_img/` from the same installation. Exclude credentials, certificates and all other configuration files. Use `POST /api/import/teddycloud` with the same preview convention. Include all siblings in each eight-digit folder. Sidecars can resolve local library references and cached audio. No external sources are fetched and no authentication values are imported. A trailing `ffffffff` is a review signal only. Check both siblings before making changes.
* Archive limits are 4 GiB compressed and expanded, 20,000 members and 512 MiB per media file. Use stored or deflated ZIPs. Temporary space must hold the upload and staged copy. The example Compose tmpfs is 2 GiB and may be the effective upload limit. An interrupted write can leave unreferenced files. Keep the source backup.
* A portable snapshot excludes the externally refreshed community index, remote images, observed tag audio IDs, device credentials, cache, accounts, integration settings, user progress, device profiles, job and activity history. For a full recovery, stop GrizzlyCloud and privately copy the complete data directory plus separately managed files. Keep account hashes, keys, settings and tokens out of Git and out of shared ZIPs.

## Events and reporting

Use `/api/state` for the latest 100 events and basic library data. Refresh on `/api/events` SSE, including on reconnect. Use `/api/history` to page through retained events according to the history limit (1,000 by default). The before cursor is exclusive. Filters include box, rUID and kind. The stats endpoint groups play starts in UTC and includes measured duration from completed intervals. A restart, disconnect, unknown end or repeated short start cannot establish listening time. Recent plays are pruned on new starts after 366 days. Browser progress uses `GET /api/progress` and `PUT /api/media/{media_id}/progress` and never generates device playback events.

## MQTT, discovery and HTTP delivery

All outbound integrations start disabled. Settings live in `integrations.json` in the data directory. This file contains plain-text configuration including credentials. Never serve it. Passwords and signing secrets are write-only through the admin API. Omission or null preserves one, an empty string clears it. Re-enter or clear the MQTT password when changing broker identity, port, TLS mode or username. The webhook URL itself is readable by administrators. Do not embed secrets in that URL.

The settings API is `GET|PUT /api/integrations`. A test via `POST /api/integrations/test` creates a real event for enabled destinations. HTTP 202 indicates queuing only. Each integration consumes a separate queue of 32 events. Slow delivery drops the oldest pending event. Events are best effort with no durable retry. Broker and webhook recipients may see names, full rUIDs, device pseudonyms and playback activity. Use trusted recipients, TLS and restrictive broker ACLs.

| MQTT topic under the chosen root | Behavior |
| --- | --- |
| `availability` | Retained online birth, offline will and normal disconnect |
| `events` | Non-retained JSON event for each observation while connected |
| `boxes/{id}/state` | Retained profile, activity, rUID, matched title and recent telemetry |

[Home Assistant discovery](https://www.home-assistant.io/integrations/mqtt/) uses the standard homeassistant prefix with retained sensor and binary sensor configurations. An online birth on `homeassistant/status` republishes Discovery and state. No commands are accepted. Use separate roots for separate installations. Changing roots or disabling discovery may require clearing stale retained topics on the old broker. The integration uses [Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html).

Webhooks are HTTP or HTTPS POSTs with the UTF-8 event JSON body. There are no redirects, URL credentials, URL query parameters or environment proxies. A configured secret adds `X-GrizzlyCloud-Signature` with the literal prefix `sha256=` and the lowercase HMAC-SHA256 hex digest of the exact request bytes. Use constant-time comparison at the receiver and reject old or repeated events. HTTP is intended for a trusted isolated network only.

## Delivery

The [CI workflow](https://github.com/HanseWare/GrizzlyCloud/blob/main/.github/workflows/check.yml) runs Python, MQTT, frontend, browser and container checks with read-only repository access. The Linux AMD64 job starts the default stack without credentials, validates the optional speaker overlay, checks the audio source and binary hashes, converts six input formats and compiles a playlist with networking disabled.

To publish a reviewed build, protect version tags and configure reviewers for the `release` environment in GitHub. Review [third-party notices](https://github.com/HanseWare/GrizzlyCloud/blob/main/THIRD_PARTY_NOTICES.md) and release the corresponding source. Create the approved tag, then manually dispatch the workflow at that tag with `publish=true`. Accepted names include `v0.1.0-preview.1` and `v1.2.3`. Ordinary pushes and tag creation never publish a package.

Only the release job receives package write permission. It repeats the conversion checks on emulated ARM64 before building the two-platform image with SBOM and provenance attestations. The tags are `ghcr.io/hanseware/grizzlycloud:<version-tag>` and `ghcr.io/hanseware/grizzlycloud:sha-<full-commit>`. No floating tag is moved. Verify package visibility and test a pull from a clean host before announcing a release. The [quickstart](getting-started.md) builds from source and works independently of GHCR. See [GitHub's container publishing guide](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images).


## Browser administration

Open Settings from the pinned navigation entry. Use [the option index](ui-crosswalk.md) or the searchable reference under Settings to locate the GrizzlyCloud control for a familiar option. The index is descriptive. It contains no configuration values. Start-only options and missing controls are marked explicitly.

The operator controls authentication with the private account file. Once enabled, the Web login page lists administrators and permits changes after reauthentication. It rejects self-deletion and external changes to the account file. Changes invalidate other sessions for the affected account. A fresh login may be necessary. Never enable accounts for the first time through an unauthenticated browser. Restart after offline file changes.

The RTNL page keeps at most 1,000 decoded events in memory. JSON export includes tag IDs and speaker pseudonyms. Treat exports as private. Notification preferences remain local. [Read states](notifications.md) are stored per account with a paginated feed over the retained history. Old browser-only read markers are not assigned to a user. The server counters reset on restart. A denied forward is a policy decision for a configured route. It does not imply a failed upstream connection.

V1 system sound mappings use the same local assignment store as tags. Bank 0–3 and slot 0–24 select the address used for a V1 content request. Unlink a slot to remove its local override. This can leave an empty local tag record. Device firmware must request a slot before any change takes effect.

The portable media archive excludes operator credentials, the inactive certificate inventory, global server preferences and browser-local UI state. Preserve the private database and operator files separately when migrating the entire deployment.
