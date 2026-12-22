# User sound packs

The **System sounds** page edits GrizzlyCloud's local V1 assignments. It does not distribute stock sounds or change a speaker's storage directly. Use audio you have permission to use. A speaker must request the corresponding V1 address for a new assignment to take effect.

## Prepare a pack

Convert audio to TAF in **Audio encoder** first. Choose one or more files, or a ZIP containing them. Each file represents one slot. The [public internal audio file reference](https://tonies-wiki.revvox.de/docs/wiki/general/internal-audio-files/) describes the hexadecimal folder and file convention.

| Example | Destination |
| --- | --- |
| `0000000A.taf` | Slot 10 in the selected folder |
| `000000010000000A.taf` | Slot 10 in folder 1 |
| `00000001/0000000A` in ZIP | Slot 10 in folder 1 |
| `content/00000003/00000018.taf` in ZIP | Slot 24 in folder 3 |

GrizzlyCloud supports folders 0–3 and slots 0–24, written in hexadecimal with eight digits per part. The .taf suffix is optional. The importer accepts stored and deflated ZIP files, up to 100 sounds, 8 MiB each and 64 MiB total. Include only sound files and their numeric folders. Duplicate slots, unrelated files, unsafe paths and malformed TAF data invalidate the pack.

## Review and apply

1. Select the destination folder for short names. The grid shows all 25 slots, including unassigned ones. Select a slot to edit its library assignment individually.
2. Choose **Preview sound pack**. Review the destination, duration, audio ID and existing title for each item. Use the play button to listen to a sample. Preview uses temporary files only.
3. Choose **Apply sound pack** to assign new slots. Existing assignments are kept unless you explicitly select replacement. Identical audio is reused. Files or assignments changed between preview and confirmation require a new preview.
4. Use **Export folder as ZIP** or **Export all as ZIP** for an archive of assigned audio. Exports contain extensionless TAF files under their numeric folders. Tag names, photos and other settings are omitted.
5. **Clear folder** asks for confirmation before removing local assignments. It retains library files and tag records. Empty slots are omitted from exports.

## Local endpoints

- `GET /api/sounds/pack` exports all folders. Add `?bank=1` for one folder. HTTP 404 means it has no assigned sounds.
- `POST /api/sounds/pack?bank=1` accepts multipart parts named `files` and returns a read-only report. Resend the same files with `listen=<16-digit-slot>` for Ogg audio, or with `revision=<preview-revision>` to apply the reviewed assignments. Only `replace=true` permits replacing conflicting assignments.
- `POST /api/sounds/unlink` accepts a JSON object with a `slots` map from lowercase slot codes to the current media IDs. Changes are rejected together if any expected ID differs.
