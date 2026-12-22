# Native HTTPS for the administration interface

By default GrizzlyCloud serves local administration over HTTP on `127.0.0.1:8787`. To switch the web UI, sign-in page and administration API to HTTPS, supply a separate certificate chain and matching private key at startup. The following example assumes a previously provisioned administrator file and certificate whose subject alternative names include IP address `127.0.0.1`.

```sh
python -m grizzlycloud --accounts /private/accounts.json --https-port 9443 --https-cert /private/web/chain.pem --https-key /private/web/server.key --host-url https://127.0.0.1:9443
```

Open [the local HTTPS interface](https://127.0.0.1:9443/) in a client that trusts the issuing CA. Verify trust and hostname before signing in. The server uses one administration port. HTTPS replaces the local HTTP listener with no redirect or plaintext fallback. Speaker connections remain independently configured.

## Operator settings

| Option | Behavior |
| --- | --- |
| `--https-port` | Choose a port from 1 to 65535 distinct from the speaker listener. Use either this option or `--port` for HTTP. |
| `--https-cert` | PEM certificate chain, starting with the currently valid administration leaf. Include a DNS subject alternative name for `localhost` or an IP subject alternative name for `127.0.0.1`. |
| `--https-key` | Separate, matching unencrypted PEM key. Restrict its permissions to the server account. The process does not prompt for a passphrase. |
| `--host-url` | Optional canonical local URL for OpenAPI. The scheme and port must match the selected listener. Only `localhost` and `127.0.0.1` are accepted. Omit credentials, paths, query and fragment. This setting does not change the bind address or expand host trust. |

Use all three HTTPS flags together. Keep both files outside the static web root and managed device certificate directory. Provision distinct credentials for administration. The server rejects shared device credential paths, hard-linked web keys, invalid certificate dates, key mismatches and certificates missing the selected local name. Client trust remains the operator's responsibility.

The server uses a dedicated [Python TLS server context](https://docs.python.org/3/library/ssl.html#ssl.SSLContext.minimum_version) with a minimum TLS version of 1.2. Web sign-in issues Secure cookies over HTTPS. Configure local accounts separately. The application preserves the local host restriction and ignores proxy headers.

## Verification and restart

* Open `GET /api/system/web` on the running CLI server to check `host_url`, `admin_port` and `https_web_port`. The latter is null on HTTP. The endpoint exposes no file paths. Without an explicit URL the server selects the loopback IP if covered by the certificate, then localhost. OpenAPI keeps its relative URLs in that case.
* The [administration access rules](admin-access.md) can enforce HTTPS on future starts. Enable this only after checking HTTPS access. If you plan to switch back to local HTTP, disable that rule over HTTPS first. A stored HTTPS-only rule rejects HTTP even after changing startup flags.
* A web-initiated GrizzlyCloud restart reuses the startup arguments, reloads the files and ends existing sessions. Reconnect and sign in again. If replacement credentials fail validation, correct them offline and restart the process.
* In container mode `--host-url` may use a different published port. The base Compose definition assumes HTTP. For HTTPS, mount the private files read-only, publish the selected port exclusively on host loopback and adapt the health check to validate the server certificate over HTTPS.
* Run `pytest tests/test_admin_https.py tests/test_admin_access.py`. The HTTPS test opens only a temporary loopback socket with a short-lived synthetic certificate. It exercises TLS, trusted hosts, session cookies, API metadata, HTTPS enforcement and authenticated application restart.
