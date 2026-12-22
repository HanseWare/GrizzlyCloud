# GrizzlyCloud

**A self-hosted library for audio, figures and connected speakers.** Give a tag a story, listen in the browser, and see what each speaker plays. The web app is available in English and German.

**Public preview** · [Documentation](https://hanseware.github.io/GrizzlyCloud/) · [Roadmap](docs/roadmap.md) · [Compatibility](docs/acceptance.md) · [Report an issue](https://github.com/HanseWare/GrizzlyCloud/issues)

![GrizzlyCloud dashboard with three synthetic recordings and no connected speaker](docs/dashboard.png)

## Try it with Docker Compose

Install Docker with Linux containers and the Compose v2 plugin. The first build downloads dependencies.

```sh
git clone https://github.com/HanseWare/GrizzlyCloud.git grizzlycloud
cd grizzlycloud
docker compose up --build -d --wait --wait-timeout 120
```

Open [the local library](http://127.0.0.1:8787/#/media), upload an audio file you own and play it. **No account, certificates or speaker are required.** The browser interface binds to loopback. Keep it private because anyone with access can edit the library. A named volume keeps your data across restarts.

Use `docker compose down` to stop and remove the container while retaining the volume. Follow the [Docker quickstart](docs/getting-started.md) to change the port, enable login or import existing TeddyCloud certificates. The default stack publishes no speaker port. Allow only trusted containers on its private network.

The image builds an audio-only FFmpeg from pinned sources and includes the source archives, build script and license texts. See [audio conversion](docs/encoding.md) and [release checks](docs/operations.md).

## What works today

- Import TAF files, convert common audio formats, edit artwork, queue playlists and check the library for broken links.
- Manage tags by their full 16-digit UID, organize figures and review separate speaker profiles.
- View playback events, manage optional MQTT discovery and signed webhooks, and export a portable library.
- Start without an upstream account. Create or import a server identity and enroll each speaker separately through [protected setup](docs/certificates.md).
- Keep custom tags local while routing permitted original titles and freshness checks through an [optional per-speaker route](docs/cloud.md). Check the credentials offline and stream downloads into a separate cache.

The initial target is the CC3200. Speaker setup requires compatible hardware, trust configuration and a dedicated private route. **The setup wizard does not flash devices.** Additional hardware, vendor cloud behavior, migration and on-device settings still need work. Check [the acceptance queue](docs/acceptance.md) before considering a migration. Keep a working installation and private backups until playback and recovery have been tested.

## Build from source

Use Python 3.12 or 3.13, uv, Node 22.12+ or 24, and npm. From this directory run

```sh
uv sync --frozen
npm --prefix frontend ci
npm --prefix frontend run build
uv run --frozen python -m grizzlycloud
```

Open [the dashboard](http://127.0.0.1:8787/) or [the API explorer](http://127.0.0.1:8787/docs). The machine-readable OpenAPI schema lives at `/openapi.json`. Upload a TAF or use MP3, FLAC, M4A, WAV, Ogg or Opus. Select a title to preview it. Create a tag with its 16-digit UID, or wait for the speaker to report one. Drop a title on a tag and confirm the assignment.

The admin listener binds to loopback with login disabled by default. Use [local accounts and sessions](docs/operations.md) for a shared machine. Keep this listener private. Do not expose it through a public proxy. The browser refreshes its snapshot after SSE events. The online indicator estimates activity over the last 90 seconds. Server connectivity and speaker connectivity are independent.

* Windows stores data under `%LOCALAPPDATA%\GrizzlyCloud`. Other hosts default to `~/.local/share/GrizzlyCloud`. Use `--data` to choose another private path. Run one process per library.
* SQLite migrations run at startup. Use the web interface to export or merge a library ZIP. For full recovery including private settings and history, stop GrizzlyCloud and copy the entire data directory and any external configuration privately.
* The [job queue](docs/media.md) converts uploads, compiles ordered playlists and audiobooks with chapter boundaries and captures bounded radio excerpts. Browser radio is live. Single-file conversions create single-chapter TAFs. Original uploads are transient. Existing TAFs keep their metadata and every byte of the original container. Both input and output are capped at 512 MiB. Conversions are serialized. Temporary space must accommodate the input, Opus intermediate and result.
* The UI is built into `frontend/dist`. For development run `npm --prefix frontend run dev` with the admin API listening on the default port.

## Figures and speaker setup

Open the [figure catalog](http://127.0.0.1:8787/#/catalog) to refresh the public community index, import custom JSON or match entries to audio and tags. [Catalog operations](docs/catalog.md) cover caching, editing and optional background updates. Community data is downloaded into the private library. No external catalog or cover is bundled.

To prepare a profile before first use, pass `--profile-cert` with the public device leaf and `--profile-name` with the desired label. Review all seven [speaker settings](docs/protocol.md#speaker-configuration-and-delivery) and the [optional upstream policy](docs/cloud.md) before connecting. The speaker requests the settings on its next freshness check.

## Verify

```sh
uv run --frozen ruff check backend tests lab
uv run --frozen ruff format --check backend tests lab
uv run --frozen mypy backend tests lab
uv run --frozen pytest -q
npm --prefix frontend test
npm --prefix frontend run build
cd frontend
npx playwright install chromium
npm run e2e
```

Alternatively set `GRIZZLYCLOUD_BROWSER=chrome` or `msedge` to select an installed Playwright browser channel. The E2E suite launches isolated servers on ports 18787 and 18788, one with an ephemeral administrator. Tests use synthetic identifiers, audio and short-lived certificates. For the optional live broker test, set `GRIZZLYCLOUD_TEST_MQTT_PORT` to an isolated loopback Mosquitto instance with anonymous test access. This publishes retained test data. Never target a real broker.

For release checks and hardware testing, read the [verification guide](docs/verification.md) and [operating instructions](docs/operations.md). Run `uv run --frozen python -m lab.parity --gaps` to audit the [UI](docs/ui-crosswalk.md) and [protocol](docs/parity.md) inventories.

## License and credits

The original backend, frontend and documentation are licensed under the [GNU General Public License, version 3 or later](LICENSE) (SPDX `GPL-3.0-or-later`). See [third-party notices](THIRD_PARTY_NOTICES.md) for dependency terms.

This independent community project draws on the public [TeddyCloud](https://github.com/toniebox-reverse-engineering/teddycloud) project, its [web app](https://github.com/toniebox-reverse-engineering/teddycloud_web) and the [RevvoX wiki](https://tonies-wiki.revvox.de/) for interoperability research. It has no affiliation with the device manufacturer. No firmware, vendor sounds, media library, private keys or device identities are included. See [architecture and provenance](docs/architecture.md).
