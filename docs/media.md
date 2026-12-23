# Media library

GrizzlyCloud stores a complete, immutable TAF for each playable item. Its lowercase SHA-256 digest is the library ID. A tag points to that ID. The 32-bit audio ID in the TAF serves the device's freshness protocol and is separate from the library ID. Never use an audio ID as a database key.

## Import and background work

Submit a multipart form with `file` and an optional `title` to `POST /api/jobs/upload`. The response is a job with HTTP 202. Supported extensions are `.taf`, `.mp3`, `.wav`, `.flac`, `.ogg`, `.opus`, `.m4a` and `.m4b`. [Embedded chapters](encoding.md#embedded-chapters) are preserved. Both uploaded files and generated TAFs have a 512 MiB limit. A complete upload needs a Content-Length header.

For ordinary audio, the worker derives the title from the explicit form value, embedded title or file stem, in that order. TinyTag reads artist, album and embedded art when available. FFmpeg reads a generated local path with a fixed demuxer. MOV external data references are disabled. The original upload is temporary. Keep source files separately for future lossless edits.

The synchronous `POST /api/media` endpoint still accepts a file and an optional title. It returns the library item directly. Use the job endpoint for metadata extraction and conversion progress.

| Request | Result |
| --- | --- |
| `GET /api/jobs` | Up to 100 recent jobs, newest first |
| `GET /api/jobs/{id}` | Current status, integer percentage, optional error and resulting media ID |
| `DELETE /api/jobs/{id}` | Request cancellation before the final commit, or return the existing terminal status |
| `GET /api/events` | SSE notifications for jobs starting, completing, failing and being cancelled, plus metadata edits |

Poll once per second while work is queued or running. Progress is an estimate based on bytes processed, input duration and the current phase. A queued upload owns a private temporary file. The queue accepts at most 16 active and pending jobs, with one job running at a time. Encoding also shares the synchronous import's encoder lock. A radio capture occupies its job slot for the requested interval. Conversion has a 30-minute subprocess timeout.

SQLite stores job summaries at submission and completion. Restarting marks unfinished work as cancelled. The server never retries a radio request on startup. It does not persist station URLs, raw uploads or FFmpeg diagnostics in job history. Progress between durable checkpoints is held in memory. An unclean process exit can leave temporary files in the OS temporary directory.

## Playlists and audiobooks

Submit a JSON body to `POST /api/jobs/playlist`. The following example uses shell variables containing two existing library IDs.

```sh
curl -X POST http://127.0.0.1:8787/api/jobs/playlist \
  -H 'Content-Type: application/json' \
  -d "{\"title\":\"A short journey\",\"kind\":\"audiobook\",\"media_ids\":[\"$FIRST\",\"$SECOND\"]}"
```

Choose `playlist` or `audiobook`. The ordered list accepts 1–99 library IDs, including repetitions. The server resolves each ID to a local TAF. File paths and URLs cannot be playlist entries. Each entry becomes exactly one chapter, including a nested compilation. FFmpeg decodes the sources and encodes a single continuous Opus stream. Re-encoding can introduce generational loss. The compiled result remains playable if a source item is later removed.

To revise a compilation, submit the entire desired order with `replace_media_id` set to the prior playlist or audiobook ID. The original remains available. A new compilation inherits artist, album, cover and chapter titles matched by source ID and occurrence. An identical result already in the library retains its existing metadata. After compilation, one SQLite transaction moves only tags that are still linked to the prior item. A failed encode leaves the prior assignments unchanged. Each revision needs all sources included in its new order.

## Chapter positions and metadata

| Request | Result |
| --- | --- |
| `GET /api/media/details` | Metadata keyed by library ID for available files |
| `GET /api/media/{id}/details` | Kind, artist, album, duration in milliseconds, cover URL and ordered chapters |
| `PATCH /api/media/{id}/details` | Edit artist, album or a complete `chapter_titles` array |
| `PUT /api/media/{id}/cover` | Upload one `file` part and return updated metadata |
| `DELETE /api/media/{id}/cover` | Remove the cover |
| `GET /api/media/{id}/audio` | Embedded Ogg Opus bytes, with HTTP byte ranges for browser playback |

Chapter entries have a title, a zero-based `start_ms` position and the optional source `media_id`. Seek with `audio.currentTime = chapter.start_ms / 1000`. These positions come from the file and cannot be changed by editing a chapter label. Titles are nonempty after trimming. Text fields are limited to 180 characters.

Cover uploads accept single-frame JPEG, PNG and WebP files up to 8 MiB and 16 megapixels. The server applies orientation, scales to fit 1200 × 1200 pixels and re-encodes to JPEG without source metadata. Use the returned `cover_url` so cache keys change after edits. Metadata lives in SQLite, covers in `covers/{media_id}.jpg` and audio in `media/{media_id}.taf`. The editable catalog contains chapter source references and cover checksums. The temporary job queue and live sessions are independent of these records.

## Radio

Browser live playback and device captures share the same source restrictions. Use a direct HTTPS MP3 endpoint on port 443 with a DNS name that resolves exclusively to public IPv4 addresses. The connector checks resolved addresses, verifies the server certificate, disables environment proxies and refuses redirects. The response must have status 200, an MP3 media type and valid MP3 frame headers. Local addresses, IP literals, credentials in URLs, HTTP, HLS, playlist URLs, encoded responses and interleaved ICY metadata are unsupported. Use sources you are permitted to play and record.

### Browser live playback

1. Submit `{"url":"https://radio.example/live.mp3"}` to `POST /api/radio/live` using an actual station URL.
2. Assign the returned `stream_url` to an audio element. The first GET initiates a verified upstream connection. Each ticket can be used once. A failed upstream handshake or invalid stream returns HTTP 502. An expired or consumed ticket returns HTTP 410.
3. Stop playback with `DELETE /api/radio/live/{id}`. Disconnecting also releases the upstream connection. Request a fresh ticket for replay.

Up to three tickets may coexist. Each lasts at most one hour and streams at most 192 MiB. The browser receives complete MP3 frames without upstream headers, cookies or leading tags. Live playback does not create a library item.

### Device capture

Submit `{"title":"Radio excerpt","url":"https://radio.example/live.mp3","seconds":30}` to `POST /api/jobs/radio`. Choose 5–180 seconds. Capture ends at the time limit, end of stream or byte budget, whichever arrives first. FFmpeg processes only the bounded local file. Short or interrupted streams can produce shorter audio or a failed job. A successful job produces an ordinary offline TAF that can be assigned to a tag. Continuous radio playback on the speaker is outside this endpoint.

### Continuous CC3200 radio requires hardware validation

GrizzlyCloud serves finalized TAFs to the speaker. A live source has no known final byte count or SHA-1 when the first header leaves the server. Rewriting a local file later cannot update bytes already received by the box.

[TeddyCloud's encoder](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/toniefile.c#L773-L778) uses a provisional payload length. Its [HTTP handler](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/http_ext.c#L242-L280) announces a finite maximum and [waits for new blocks](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/http_ext.c#L359-L375). The [defaults](https://github.com/toniebox-reverse-engineering/teddycloud/blob/7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd/src/settings.c#L397-L401) allow 2 s of buffering and 240 MiB minus one byte per stream, potentially reserved on the SD card. This is a bounded growing download. Whether CC3200 firmware EU_V3.1.0_BF2-0 starts playback before validating the complete payload or accepts a restart remains unverified.

1. In a lab harness, generate a time-coded source in real time. Check continuous Ogg granules, complete 4 KiB blocks, bounded buffering, backpressure and a small storage cap. Keep unfinished data out of the library.
2. On an isolated box, first confirm a finalized TAF. Then measure time to audible playback and RTNL events while the source is still being generated. Compare announced and received bytes, SD usage, stalling and cap exhaustion.
3. Exercise tag removal, replacement, network loss and source failure. Check freshness and `Range`/`If-Range` retries against retained bytes and a new audio ID. Require prompt encoder shutdown, no stale replay, no retry loop and successful recovery to the finalized TAF.

## Format and verification

The first 4096 bytes contain a big-endian header length and Protobuf metadata. The import path checks the declared length, payload SHA-1, Opus headers and 4 KiB Ogg framing. SHA-1 is required for file compatibility. Import checks cannot prove that every Opus packet will decode on the target firmware.

GrizzlyCloud encodes 48 kHz stereo Opus at 124400 bit/s CBR using 20 ms frames. Eleven 311-byte packets share the first audio block with the Opus headers. Later full blocks each hold thirteen packets. One final partial page is allowed. Chapter positions address payload blocks. A non-final track is padded with less than 260 ms of silence so the next chapter starts on a block boundary. The first block accounts for the encoder's 312-sample pre-skip. Duration and seek positions use Ogg end granules with pre-skip removed.

The [community format description](https://tonies-wiki.revvox.de/docs/wiki/general/audio-file-format/) documents the TAF fields and block restriction. [RFC 7845](https://www.rfc-editor.org/rfc/rfc7845.html#section-4) defines the Ogg Opus timing rules. The [FFmpeg manual](https://ffmpeg.org/ffmpeg.html) describes filter graph arguments.

Run `uv run pytest backend/tests/test_media_jobs.py`. Tests synthesize tones, verify frequencies after compilation and decoding, exercise metadata and tag updates, and use an ephemeral loopback HTTPS station with a test-only trust store. No external radio or production device is contacted. Hardware playback and physical chapter navigation still require a CC3200 test.
