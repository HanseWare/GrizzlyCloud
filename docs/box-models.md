# Speaker models

Open **Devices → Speaker models**. Choose the community or custom file selector before importing a JSON array (up to 2 MiB). Each model number must be unique. Imports merge by ID within the selected source. Duplicates, cross-source collisions and invalid rows reject the entire batch. An empty array changes nothing. A library supports up to 1,000 models.

The [community file](https://github.com/toniebox-reverse-engineering/tonies-json/blob/release/tonieboxes.json) and [RevvoX custom format](https://tonies-wiki.revvox.de/docs/tools/teddycloud/tecdoc/toniesboxes-custom-json/) use the same structure. The file picker accepts both custom filename spellings. The exports are named `tonieboxes.json` and `tonieboxes_custom.json`.

```json
[{"id":"11-9999","name":"Mint","img_src":"http://example.local/mint.png","crop":[0,-10,1.3]}]
```

Search by name or number, create and edit custom entries or reimport community metadata. IDs contain up to 64 ASCII letters, digits, dots, underscores or hyphens, beginning with a letter or digit. The optional crop adjusts horizontal and vertical displacement in percent and scale. The URL is optional HTTP(S) metadata without credentials, query or fragment. GrizzlyCloud never loads it. Upload a local still image to show it on the assigned profile. Uploads are limited to 8 MiB each and 32 MiB of normalized images in total.

Choose a model for each known speaker, or select **Unassigned**. Assigned models must be detached before deletion. Changes affect display only. Assignments and local images persist in SQLite and are excluded from JSON exports. Keep separate copies of your source images.

The administration API uses `/api/box-models`. GET lists entries and assignments. POST creates a custom entry. PUT or DELETE on `/{id}` edits or removes it. GET, PUT and DELETE on `/{id}/cover` read, upload or remove local artwork. PUT on `/assignments/{box}` accepts `{"model":"11-9999"}` or `{"model":null}`. POST JSON arrays to `/import/community` or `/import/custom`. GET the corresponding `/export/community` or `/export/custom` to download metadata.
