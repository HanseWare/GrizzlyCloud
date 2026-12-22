# Decoded RTNL logging

Open **RTNL log** at `#/rtnl`. Settings take effect when saved and persist in `logging.json` in the data directory. An unreadable or invalid configuration disables decoded logging until you save valid settings.

| Setting | Default | Scope |
| --- | --- | --- |
| Console level | WARNING | The GrizzlyCloud application logger. DEBUG, INFO, WARNING, ERROR and CRITICAL are supported. INFO and DEBUG also print recognized RTNL event names and volume values while decoded logging is enabled. |
| Colors | On | Highlight events in the browser and color console messages on interactive terminals. Files contain plain text. |
| Log decoded events | On | Keep up to 1,000 recognized decoded events in memory. Turning this off clears the live list and stops text logging. |
| Save a text file | Off | Write a bounded, rotating text log to the data directory. Requires decoded logging. |

The browser's pause button stops refreshes on that page. It does not change server collection. The console level does not change file capture or enable network tracing. These controls are independent of playback history, the application event database, MQTT and webhooks.

## What each export contains

* **JSON** exports the current filtered live list. It can include device pseudonyms, tag IDs, audio IDs and volume values. Treat it as private.
* **Download text** combines the previous and current files in chronological order. Each line contains a UTC timestamp and a recognized event name. Only volume changes can include a numeric value. There are no device, tag or audio IDs, free-form messages, raw frames, headers or authentication material. Timestamps can still reveal activity.
* The panel shows the last eight stored lines, retained size, dropped line count and file errors. Existing files remain available when recording stops. To remove them, stop the service and remove only `rtnl.log` and `rtnl.log.1` from its data directory.

Each file is limited to 256 KiB. When the current file fills, it replaces the previous generation. A worker writes batches from a 256-entry queue. If storage falls behind, the oldest pending entries are dropped. A write failure increments the unsaved count and leaves device handling available. Normal shutdown waits for pending writes. The count resets on restart.

## Administration API

* `GET /api/system/rtnl?after=0` reads decoded events from memory, newest first. The cursor is a process-local sequence number.
* `GET /api/system/rtnl/settings` returns the settings, retained byte count, total limit, error flag, dropped line count and preview.
* `PUT /api/system/rtnl/settings` replaces the settings. Send the contents of the response's `settings` field, for example `{"enabled":true,"file":false,"level":"WARNING","color":true}`.
* `GET /api/system/rtnl/file` downloads plain text from both generations. The endpoint accepts no filesystem path. It rejects linked or oversized log files.

These routes belong to the administration interface. Keep it on loopback or behind authenticated access. To run the isolated tests use `pytest tests/test_human_log.py tests/test_operations.py`.
