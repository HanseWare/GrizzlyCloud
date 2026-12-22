# Administration access rules

Open **Web login** at `#/accounts` and scroll to **Administration access rules**. All rules start disabled. They apply to HTTP requests on the administration app, including the sign-in page, static UI and API. They have no effect on speaker connections, MQTT or outbound traffic.

Keep the existing loopback binding, trusted host restrictions and account settings in place. These checks supplement authentication. Request headers can be missing or misleading. A visit to `/robots.txt` alone does not establish a client's identity or intent. The [Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309.html#section-1) describes crawler behavior.

## Configuration

Start with warnings and review the observed matches before enabling rejection. Choose at least one check for these actions to have an effect. Each request counts once, with the first matching reason in this order — HTTP when HTTPS is required, robots.txt, a listed domain, then a crawler token.

| Setting | Effect |
| --- | --- |
| `warn_access` | Increment the warning count and show the latest reason and UTC time. Send at most one anonymous warning per minute to the GrizzlyCloud logger. Its configured severity threshold still applies. |
| `lock_access` | Return HTTP 403 to a matching request and increment the blocked count. Other requests continue normally. No account, client address or device gets a persistent ban. |
| `on_robots_txt` | Detect the exact decoded path `/robots.txt`, ignoring case and query parameters. This does not publish a robots file. |
| `on_blacklist_domain` | Match listed hostnames and their subdomains in Host, Origin and Referer. The existing outer host allowlist can reject a request before this check. |
| `domains` | Enter up to 48 DNS names, one per line. Use ASCII or Punycode without a scheme, port, path or wildcard. Names are lowercased and duplicates removed. IP literals and localhost names are excluded. There are no DNS lookups. |
| `on_crawler` | Look for bot, crawler, spider or slurp at the end of a User-Agent token. False positives and unrecognized crawlers are possible. |
| `https_only` | Independently reject cleartext administration requests with HTTP 403, including login and health checks. No redirects. The setting can only be enabled from an administration request whose ASGI scheme is HTTPS. |

The standard local HTTP server leaves the HTTPS checkbox unavailable. This option does not start a TLS server. The application does not interpret Forwarded or X-Forwarded-Proto headers. A proxy that terminates TLS and forwards plain HTTP to the standard server must enforce HTTPS itself. Do not rely on an untrusted header to select the request scheme. Verify the deployment and its health checks before enabling this policy.

## Storage and recovery

The settings file is `admin-access.json` in the data directory. Counters and the last warning are process-local. No IP address, URL, User-Agent string, credentials or other request contents are included in these warnings.

Saving a rejection rule that matches the current administration request returns HTTP 409. An unreadable or malformed settings file returns HTTP 503 on the administration app. For offline recovery, stop GrizzlyCloud, preserve the original file privately, correct the settings or move the file out of the data directory, then restart. An absent file restores the disabled defaults.

## API and verification

Read `GET /api/system/admin-access` for `settings`, `https`, `warnings`, `blocked`, `last_reason` and `last_at`. Send the complete settings object as JSON to `PUT /api/system/admin-access`. Omitted fields take disabled defaults. For example, the following configuration counts crawler and robots requests without rejecting them.

```json
{
  "warn_access": true,
  "lock_access": false,
  "https_only": false,
  "on_blacklist_domain": false,
  "domains": [],
  "on_crawler": true,
  "on_robots_txt": true
}
```

Run `pytest tests/test_admin_access.py` for in-process checks covering persistence, status reporting, authentication, cross-site rejection, trusted hosts and HTTP/HTTPS handling. The tests use synthetic ASGI request scopes and no network connections.
