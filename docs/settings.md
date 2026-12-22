# General settings

Open Settings in the administration interface. Basic shows playback, media and the most common server facts. Advanced adds catalog scheduling, history, online status and cloud preference. Expert adds protocol fields and heartbeat throttling. Search includes hidden levels. Modified shows saved deviations from the current defaults and pending changes. Per-row resets and Reset all are staged until Save.

## Scope and inheritance

The server keeps global preferences in its local SQLite database. It applies the operator's startup values first, then saved global defaults, then explicit per-box values. A newly provisioned certificate profile inherits the listener settings. Existing explicit profiles remain in effect. Use the profile editor to clear individual device overrides. A global reset preserves device profiles, access restrictions, forwarding permissions and integration credentials.

A device takes new playback settings on the next freshness check. Existing local assignments and content stay unchanged. Disabling local preference allows a valid upstream response only on devices already permitted to use cloud freshness. Without one the local settings still apply. The two experimental protocol fields use 7 and 1 while overrides are disabled. Their semantics remain unknown.

| Area | Effect |
| --- | --- |
| Playback | Speaker and headphones use 25% steps encoded as 0 through 3. LED values 0, 1 and 2 mean on, off and dimmed. Tapping controls skipping and direction. |
| Media | New conversion jobs can independently import embedded title, artist and album or artwork. An explicit title wins. These switches leave duration detection and existing media intact. |
| Catalog | The catalog and general settings share one configuration. Automatic refresh can contact the configured external source immediately when enabled. Zero disables the timer. Online covers allow on-demand downloads. Cached files remain available. |
| Activity | Online status uses elapsed time since the last contact. The heartbeat interval limits repeated updates and must stay below the online window. Lowering history retention can permanently delete older events when the next event is recorded, including a settings event. |
| Operator facts | The running service supplies read-only flags, configured ports and counts. Private paths, network destinations, identities and secrets are excluded. |

## Delivery history

The box editor shows the last completed freshness response, its UTC timestamp, the selected source and all seven wire values. GrizzlyCloud keeps only the latest reply per speaker in the local database. A restart marks the next sync as pending and retains this historical reply. The previous reply never overrides the current profile. A failed request or an unsent response does not replace the record. A completed response does not prove that the speaker applied its settings. Older freshness event counts cannot reconstruct past values.

## API

`GET /api/settings` returns editable `values`, `defaults`, inclusive numeric `limits`, read-only `facts` and a `revision`. Send a sparse patch to `PUT /api/settings`. Include the revision when editing a snapshot. A stale revision yields HTTP 409. Unknown keys, wrong JSON types, out-of-range values and read-only facts yield HTTP 422. A null value restores the current default. Changes publish `settings.updated`.

```json
{
  "values": {
    "speaker": 1,
    "headphones": null,
    "online_seconds": 120,
    "import_artwork": false
  }
}
```

The catalog also supports `GET /api/catalog?custom=true` to search only personal or modified entries. `GET /api/catalog/export/custom` downloads their effective metadata in a compatible JSON array. It includes remote image URLs but omits local picture bytes, tag links and media links. Use a full backup to transfer private artwork and associations.
