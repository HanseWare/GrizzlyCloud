# Catalog automation

Both features start disabled. Settings persist in the local library database. Neither requires a speaker.

## Cover preloading

Open **Catalog → Preload covers** after importing a catalog. First enable online covers under catalog sources and save. This allows requests from GrizzlyCloud to the public image hosts specified in the catalog, including custom entries. Only enable it for sources you trust.

Start a batch of 1–500 distinct image URLs (default 100). Optionally enable a batch of up to 100 after each successful catalog refresh or personal JSON import. A refresh with no metadata changes can still find stale images. Only one batch runs at a time. An automatic trigger during an active run is skipped. Use **Cancel** to interrupt the current batch, or disable online covers to cancel it and disable automatic runs. Previously cached images remain available offline.

- Manual artwork, fresh cache entries (14 days), duplicates and images in the ten-minute failure cooldown are skipped.
- The worker shares the existing HTTPS downloader, cache locks and 256 MiB cache with on-demand requests. It fetches one image at a time, pauses 250 ms between attempts and stops after 15 minutes. Each response is limited to 8 MiB and checked before image conversion.
- Progress counts processed candidates, including failed requests. The additional count is the number outside the selected batch at start. Run another batch to process more. Restarting GrizzlyCloud clears the transient job status.
- The cache can evict older images, so a large catalog may exceed offline capacity.

## Personal catalog history

Open **Custom models → Local backups**. Choose **Back up now** or set a 1–168 hour interval. Zero disables the timer. The service checks overdue schedules on startup and saves only when the current state differs from the newest snapshot. Retain 1–16 versions (default 5). Reducing this number immediately removes excess versions. Individual versions can also be deleted.

Snapshots include custom entries, field overrides, local artwork and explicit catalog links. They exclude community data, cached images, observed playback, media files, tags themselves and service settings. A snapshot is limited to 32 MiB, including base64 artwork. Oversized snapshots are refused. Keep a separate full archive for migration or disk failure. The local versions live in the same SQLite database as your library.

**Restore** replaces all personal catalog data after confirmation. The service verifies the selected snapshot, saves the current state as an undo point and restores the selected state in one transaction. If the undo point exceeds the limit, the restore stops without changing your data. Normal retention applies, so with one slot the undo point can replace the selected snapshot. Links to deleted tags or media are skipped. Overrides for absent community entries only become visible when the corresponding catalog IDs exist again.

## Administration API

All paths below are relative to `/api/catalog`.

| Method and path | Request or result |
| --- | --- |
| `PUT /settings` | `{"online_covers":true,"cache_preload":true}` enables automatic batches. |
| `GET /preload` | Automatic setting, cache usage and progress. |
| `POST /preload` | `{"limit":100}` or `{}`. Returns 202, or 409 when disabled or busy. |
| `DELETE /preload` | Cancel a running batch. |
| `GET /backups` | Schedule, latest check and snapshot metadata. |
| `PUT /backups/settings` | `{"hours":24,"keep":5}` applies the schedule and retention. |
| `POST /backups` | Save the current personal state if changed. |
| `POST /backups/{id}/restore` | Requires `{"replace":"personal-catalog"}`. |
| `DELETE /backups/{id}` | Permanently remove a single snapshot. |

The tests in `tests/test_figures_automation.py` use a temporary SQLite library, generated images, an in-process ASGI client and a blocked outbound connector.
