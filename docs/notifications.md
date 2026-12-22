# Notification history

Open **Notifications** to search the SQLite activity history beyond the 100 events on the live dashboard. The history limit follows the existing `history_length` preference (default 1,000, range 100–100,000). Old events and their individual read markers are removed together as the limit is reached. Notifications do not copy event data to another archive.

Use **Show in this browser** to include issues, speaker activity or library events. Initially only issues are shown. Issue names take priority, so a failed playback event belongs to issues. These switches also control the unread dot and persist locally in the browser.

Filter by speaker, or search event names, titles, rUIDs, speaker IDs and event details. Search treats `%` and `_` as literal characters. Pages show 25 events each, newest first. Use the arrows to move through history and refresh to return to the newest matches.

Use the envelope button to mark a single event read or unread. **Include read** reveals previously read items. **Mark all as read** includes hidden categories and filtered events through the latest ID in the loaded response. Events arriving afterwards remain unread.

Read status persists server-side by signed-in administrator name. Without administrator accounts, all local users share one read state. A previous browser-only read marker is not transferred to an account. Old events can initially appear unread. Category preferences remain browser-local.

## Local API

| Request | Behaviour |
| --- | --- |
| `GET /api/notifications` | Returns `items`, `latest`, `retention` and `next_before`. Pass `next_before` as `before` to fetch older events. The default `limit` is 25, with a maximum of 100. |
| `PUT /api/notifications/{event_id}/read` | Set a single read state with `{"read":true}` or `{"read":false}`. |
| `PUT /api/notifications/read` | Set `through` to the latest ID from a nonempty response. The server rejects future IDs. |

GET accepts `q` for substring search, `box` for exact speaker ID and boolean `issues`, `boxes`, `library` and `unread_only` filters. The API defaults to all categories and includes read events. The server derives the account from the session.

Run `python -m pytest -q tests/test_notifications.py` for isolated in-process tests.
