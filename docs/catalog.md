# Figure catalog

The catalog lets you identify a figure independently of the audio assigned to its tag. You can use it with a personal JSON file, a public catalog, or both. A new installation starts with no catalog data. Scheduled updates and external cover downloads are off by default.

## First use

1. Open the catalog's source settings and refresh the community catalog, or import a local JSON file. The default source is the [community toniesV2.json release](https://raw.githubusercontent.com/toniebox-reverse-engineering/tonies-json/release/toniesV2.json). A custom source must provide a direct public HTTPS JSON file.
2. Search by model, title, series, episode or numeric audio ID. The language filter `de` includes `de-de` and `de-ch`, while a region-specific code selects only that locale. Search is case- and accent-insensitive.
3. Review automatic matches before adding a manual link to a tag or library item. Choosing a figure changes identification only. Playback still uses the existing media assignment.
4. Optionally enable online covers. Opened covers are cached locally. Transparent catalog renders are cropped to the visible figure and composited on white before JPEG encoding. Personal images keep their original framing. Visit the figures you need before going offline, or upload your own images.

The JSON source and its images belong to their respective publishers. GrizzlyCloud does not ship a copy of the community database, cover artwork, audio previews or media. Consult the [source project](https://github.com/toniebox-reverse-engineering/tonies-json) before reusing its data outside your installation.

## Data formats and personal edits

Local imports merge into a personal layer. The following synthetic example is sufficient for a searchable figure.

```json
[
  {
    "model": "LAB-001",
    "title": "The Paper Boat",
    "series": "Home stories",
    "episodes": "A rainy afternoon",
    "language": "en-gb",
    "category": "story",
    "tracks": ["Departure", "Home again"],
    "audio_id": ["123456"]
  }
]
```

The parser accepts [tonies.custom.json](https://tonies-wiki.revvox.de/docs/tools/teddycloud/tecdoc/tonies-custom-json/) and legacy tonies.json fields. A minimal entry needs a model and a title or series. Audio IDs may be decimal strings or unsigned 32-bit numbers. The optional `hash` array contains 40-character SHA-1 payload checksums in the same order as `audio_id`. For standalone JSON imports, the optional `pic` is a direct public HTTPS image URL. Standalone imports ignore local file references and insecure image URLs.

The V2 form uses articles and variants. A variant can contain `series`, `episode`, `track-desc`, `image`, `language`, `category` and an `ids` array of objects with `audio-id` and optional `hash`. The unnumbered stock placeholder is skipped.

Both formats use the model as the primary identity. When a file lists multiple editions for a model, language and title distinguish them. Track names distinguish editions that also share a title. Reordering the same records preserves their IDs. If a publisher changes these identity fields or splits a formerly unique model, review existing links. Ambiguous duplicate entries are rejected. Imports support UTF-8 JSON up to 32 MiB and 20,000 normalized entries per layer.

A personal record with the same identity takes precedence over a downloaded one. Field edits are kept separately and survive catalog replacement. Uploading new personal JSON replaces matching personal records and leaves unrelated entries intact. Resetting an edit restores the underlying field values. Deleting a personal entry reveals any underlying community record. Personal cover uploads accept a single JPEG, PNG or WebP of up to 8 MiB and 16 megapixels. The resulting JPEG is stored locally without the original image metadata.

## Offline migration of custom figures

The TeddyCloud ZIP importer can migrate a personal catalog with or without the library. Keep these paths under one shared export folder. Include only the files you need.

```text
config/tonies.custom.json
data/www/custom_img/boat.png
```

A `pic` of `/custom_img/boat.png` selects the local picture from this export. The importer also recognizes `www/custom_img/` and `custom_img/` as image folders. It rejects ambiguous archive roots and duplicate sources. A missing, unsupported or remote picture generates a warning. The ZIP importer neither fetches nor saves external picture URLs. It normalizes supported pictures to JPEG before storing them.

Use **Backup** and **TeddyCloud import** to preview the ZIP, then confirm the additions. Existing personal records and pictures win independently. Each new picture counts toward both the picture total and the personal catalog total. A new picture can therefore be added to an existing model without replacing its details. Tag model hints and matching audio IDs connect these records to the library. See [backups and migration](operations.md#backups-and-migration) for size limits and API usage.

## Identification rules

- An explicit tag choice wins. An imported model hint can identify a unique edition. For multiple editions, audio evidence must resolve exactly one candidate within that model.
- Otherwise a tag inherits its assigned library item's figure. Users can select the item's figure manually. Without a local assignment, an observed playback audio ID can identify the tag.
- Automatic matching checks the audio ID and the TAF payload checksum when available. It also recognizes the legacy TeddyBench offset of `0x50000000` when there is no direct ID match. A known conflicting checksum excludes that edition. Exact checksum matches take precedence over entries with no checksum. Among equally eligible candidates the personal layer wins. An ambiguous result stays unassigned.
- Repeating the same observed ID without a checksum preserves the previous checksum. A changed ID discards that evidence. Forgetting a tag clears its observation. Resetting just the figure choice returns to automatic matching.
- Tag names, photos and media files stay unchanged. Local audio IDs, checksums and tag identifiers are never interpolated into catalog or cover requests.

## Network and storage

Only a manual refresh or an enabled schedule downloads JSON. Refresh uses an ETag when available. A successful response replaces the downloaded layer in a single transaction. Validation failures and network errors keep the last usable snapshot. Scheduling accepts 1–168 hours or 0 to disable. A missing or overdue snapshot can refresh immediately after enabling the schedule.

The fetcher requires HTTPS on port 443 and a DNS name resolving only to public IPv4 addresses. It verifies TLS certificates, ignores environment proxies, sends no cookies or credentials and refuses redirects. The catalog URL cannot include a query string. Cover URLs may have CDN query parameters. The remote host sees the server's IP and the requested URL. Keep online covers disabled if third parties must not learn which images you view.

Only the local cover route is sent to browsers. Remote images are fetched on demand, decoded and normalized. The local cache uses a 256 MiB content budget, a 14-day refresh interval and a 10-minute negative cache for failed requests. An expired cached image remains usable offline or when its refresh fails. SQLite may retain free pages after eviction.

The local database holds downloaded records, overrides, user images, explicit choices and the image cache. Personal backup data includes custom records, field overrides, local image uploads and explicit links. It excludes the external snapshot, downloaded covers, source configuration and observations. After restoring, refresh the corresponding source to make links to external records available.

## HTTP API

All routes below are relative to `/api/catalog` on the administration listener. A `catalog.updated` event asks connected clients to refresh their view.

| Request | Purpose |
| --- | --- |
| `GET /api/catalog` | Search with `q`, `language`, `category`, `audio_id`, `offset` and `limit` (1–100, default 36) |
| `GET /status` | Counts, languages, categories, active source, last successful check and any refresh error |
| `POST /refresh` | Use `{}` for the current source, `{"url":""}` for the default or supply a public JSON URL |
| `PUT /settings` | Change `online_covers` or `auto_update_hours` |
| `POST /import` | Merge a multipart `file` into the personal layer |
| `GET /{id}` | Read one figure |
| `PUT /{id}/override` | Merge changed fields only. Editing audio IDs also clears their original checksum associations |
| `DELETE /{id}/override` | Reset field edits |
| `GET /{id}/cover` | Read the local JPEG, fetching a public source image only if enabled |
| `PUT /{id}/cover` or `DELETE /{id}/cover` | Upload a multipart `file` or remove the personal image |
| `DELETE /{id}` | Remove a personal record |
| `GET /links` | Resolve local media and tags. Separate arrays identify explicit choices |
| `PUT /tags/{ruid}` or `PUT /media/{media_id}` | Set `{"figure_id":"…"}` or clear with `{"figure_id":null}` |

Run `uv run pytest tests/test_figures.py` for generated test data and offline checks. The test suite blocks outbound catalog traffic.
