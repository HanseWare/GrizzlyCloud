# TAP playlists

The Playlists page accepts and exports the [public TAP JSON format](https://tonies-wiki.revvox.de/docs/tools/teddycloud/tecdoc/playlist-tap-json/). A TAP file describes an ordered list of sources. Transfer the audio separately.

1. Upload the source audio to the local library or import it from an archive.
2. Choose **Import TAP** and select a UTF-8 document up to 256 KiB with 1–99 entries.
3. Check every source in the preview. Listen to a local match or use **Choose source** to replace it from the searchable library. Remove any remaining unresolved entries. Edit chapter titles and use the arrows to reorder them.
4. Choose **Playlist** or **Audiobook** and create the collection. One source becomes one chapter, including when a source already has chapters. Repeated entries keep their order and can have distinct names. The resulting TAF can be played, downloaded and assigned like other media.

## How matching works

GrizzlyCloud treats `lib://` paths as lookup keys. An exact `by/audioID/<decimal>.taf` or `by/sha256/<digest>.taf` reference selects a unique local audio ID or content digest. Other paths match virtual folders and the filename without its extension, then the filename alone against local titles. These comparisons ignore case. Ambiguous or missing sources require a choice. Review title matches especially carefully when folders have changed.

Preview never opens a path from the document or retrieves a network resource. External URLs, absolute paths and unsafe references appear as blocked entries. The original document, cache path, cached audio ID and unknown fields are discarded. URL-like names and common credential or device identifier patterns are suppressed. Check free text for private information before sharing a file.

## Play a random title

Assign a playlist or audiobook to a tag and enable **Random** in the tag editor. GrizzlyCloud then delivers one of its source titles instead of the whole compilation. Every sync asks the speaker for a new download, and each download picks another title than the last one. An interrupted download continues with the same title. The speaker needs Wi-Fi to change the title and may repeat its stored title until the next sync.

At least two source titles must still be in the library. Otherwise the complete playlist plays. The option applies to V2 content requests. V3 and TB2 speakers play the complete playlist. In the API it is the `shuffle` flag of a tag.

## Export and API

**Export TAP** uses current chapter labels and generates fresh library references. Place the matching TAFs at the indicated paths in the destination library. A unique nonzero audio ID uses the usual audio ID directory. For a collision or zero ID, create the indicated `by/sha256` directory and use the digest filename. The output cache path uses `by/tapID` and the exported `audio_id` is zero so the destination can regenerate its cache. A deleted source prevents reference export. The compiled TAF remains available.

- `POST /api/playlists/tap/preview` accepts the raw JSON document and returns a suggested name and ordered tracks with match status and nullable local media ID. It creates no job.
- `POST /api/jobs/playlist` accepts confirmed `media_ids`, `title`, `kind` and an optional `chapter_titles` array with one label per track. Revisions that move links inherit existing chapter names and cannot specify that array.
- `GET /api/media/{media_id}/tap` returns the JSON attachment for a playlist or audiobook. Missing sources return HTTP 409.

The import is a local compilation workflow. It does not preserve foreign cache paths or provide on-demand streaming of remote playlist entries.
