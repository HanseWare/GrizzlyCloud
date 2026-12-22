# Library validation

Open **Backup → Library health** to run a read-only scan. The three additional checks are selected initially. They affect only the current scan. They never alter imported audio, playback, device responses or stored assignments. The scan reads a snapshot of database records, then examines files without blocking normal library work. Repeat the scan after concurrent changes.

The base check always verifies stored file size, complete-file SHA-256, header identity and chapter count, basic timing, metadata, cover and tag images, links and possible UID or audio ID collisions.

| Additional check | Scope | Follow-up |
| --- | --- | --- |
| Full TAF | Reads the complete payload in 4 KiB blocks, checks the header's payload checksum, Ogg CRCs, page structure and order, serial consistency, continuation flags, granules, stream boundaries and Opus headers. Also reports metadata without a library item. | Compare with a known good backup or re-encode the original. Block numbers start at zero after the TAF header. |
| Playlist sources | Checks the stored recipe of each playlist and audiobook, including imported TAP compilations. Reports missing, broken or self-referencing sources and lists exceeding 99 chapters. Repeated tracks are valid. | Restore a missing original or make a revised compilation. Losing an original does not invalidate the compiled audio. |
| Chapter positions | Checks the first position, strict ordering of block offsets and sample starts, and starts at or beyond the end of playback. | Inspect the first flagged chapter, numbered from one, and rebuild from the original audio if necessary. |

A missing Ogg end-of-stream flag on an otherwise complete, checksum-valid stream is a compatibility warning. Check playback through the final packet. This warning alone never invalidates an assignment. A truncated page, unfinished packet or checksum mismatch still fails validation.

Follow the issue links to the affected entries. Available actions open the existing tag, artwork or playlist editor. Changes still require explicit saving. Re-run the scan after remediation. The scan checks container structure and metadata without decoding every Opus packet or testing physical hardware.

## API

`POST /api/library/check` retains the basic scan when called without options. Add any combination of `full_taf_validation=true`, `tap_taf_validation=true` and `track_pos_taf_validation=true` as query parameters. The optional `checks` object records the selected options and totals for Ogg pages in fully verified payloads, source references and chapter positions examined. A concurrent scan returns HTTP 409. Unsaved TAP documents can be checked separately with the [TAP preview](playlists.md).
