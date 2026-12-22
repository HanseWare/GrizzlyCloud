# Certificates

Open **Certificates** in the local administration UI to check the startup configuration or inspect a public X.509 certificate. These endpoints use the same access controls as the rest of the admin app. Keep administration on loopback. Configure administrator accounts when other local users have access.

## New installation without TeddyCloud

A speaker with custom firmware connects only to a server whose certificate authority (CA) it knows. GrizzlyCloud can create that CA and a matching server certificate.

Open **System → Set up a speaker**. The page needs no command line:

1. **Create certificates.** GrizzlyCloud stores them in `device-certs` inside the data directory.
2. **Prepare the speaker.** Back up its memory first. Then copy `ca.der` to it as described for your custom firmware, and point its server names to GrizzlyCloud. GrizzlyCloud does not flash speakers.
3. **Allow the speaker.** Choose `client.der` from the speaker backup. It is the public certificate. Private keys are rejected in the browser. Up to 32 speakers are possible.
4. **Turn on access.** Choose the address of this server on your home network. The speaker always connects to port 443. Only private addresses are accepted. GrizzlyCloud opens the port immediately and after every later start.
5. **Check the connection.** The page shows the first accepted connection, or the reason for the last rejected one.

Adding or removing a speaker restarts the device port and disconnects speakers briefly. If a change fails, the previous state is restored. If the port cannot be opened at startup, the page shows the reason and the administration stays available.

Without web sign-in, changes are possible only in a browser on the device running GrizzlyCloud. With web sign-in, every change needs the current password. Docker starts without web sign-in. For protected changes over the Docker bridge, use the [temporary administrator procedure](getting-started.md) or a configured account. Offline import works without any account. To reach a speaker you also need a separate private port mapping. The default stack publishes only the web interface.

The choice is stored in `device-setup.json` in the data directory and contains no private keys. Library archives do not include it.

### Keep TeddyCloud certificates

If the speaker already trusts a TeddyCloud, choose **Yes, keep the TeddyCloud certificates** in step 1 and select these files from its `certs/server` folder: `ca-root.pem` (or `ca.der`), `teddy-cert.pem` and `teddy-key.pem`. PEM and DER are accepted regardless of the file name. The speaker then needs no change in step 2 except that its server names must point to GrizzlyCloud.

GrizzlyCloud checks that the three files belong together and are currently valid, then stores copies in `device-certs` with the marker `imported.txt`. It never replaces an existing folder. The CA key is not needed, so GrizzlyCloud cannot issue further certificates from that CA. The server key must be an unencrypted RSA key. It is accepted only over HTTPS or through a loopback address, and the API never returns it.

### With startup options

`--device-host` or `--cert` take precedence and make the page read-only. For a new CA, start with `--create-certificates` and save `ca.der` under **Certificates**. Then restart with `--create-certificates --device-host ADDRESS --trust client.der`.

The files are reused on every later start and never replaced. An incomplete or mismatched folder stops the start with an error. **Back up `device-certs` privately.** Library archives do not contain it. If you lose it, every speaker needs a new `ca.der`. Anyone with `ca-key.pem` can impersonate your server to these speakers. The API offers only public certificates for download.

Existing certificates also work through `--cert`, `--key` and `--chain`.

With `--trust`, prefer the certificate of a single speaker. If you pass a CA certificate instead, every speaker with a certificate from that CA can connect until you block it under **Boxes**.

This path is tested with a simulated speaker. A real speaker with a CA created by GrizzlyCloud has not been tested yet.

## Startup inspection

For an offline check, start GrizzlyCloud with `--inspect-credentials`, `--cert`, `--key`, `--trust` and optionally `--chain`. Use private paths outside the checkout. This mode keeps the device listener closed. The separate `--profile-cert` option also prepares a speaker profile, so omit it when you only want to inspect a file. To inspect a speaker certificate without changing a profile, use the public file picker.

The startup snapshot lists the server leaf, additional chain certificates, configured device trust and any supplied profile leaf. It reports validity dates, a SHA-256 fingerprint, key algorithm, certificate role and whether the configured server key has the same public key as the server certificate. The private key and configured paths are never available through the API. Only the operator's startup options can select those files. Refreshing this view checks dates and listener state against the startup snapshot. Restart after rotating files.

A separate indicator shows whether the device TLS listener is running. A matching key and current validity window alone do not prove that a speaker will accept the server chain. An exact leaf match or direct issuer signature is a local diagnostic. This view does not reconstruct full chains, check revocation, contact external services or run a handshake. The independent mTLS listener still enforces authentication.

## Public inventory

1. Choose up to 16 **public** PEM or DER files with one certificate per file, each up to 64 KiB. Avoid bundles. Never select a private key. The browser screens common key formats and mixed PEM bundles before uploading. The server independently parses the certificate.
2. Review the fingerprint and validity dates in the preview. The initial inspection creates no database entry. Certificates that expire within 30 days are flagged.
3. Save a public copy to retain it in the local SQLite inventory. The inventory stores canonical DER and its fingerprint. Reimporting the same certificate is idempotent. The limit is 128 imported certificates. A public certificate may still identify its owner, so handle the database and downloaded files privately.
4. For a current speaker leaf, choose **Prepare speaker** and provide a display name. The profile uses the same certificate fingerprint as the device listener. Existing profiles keep their settings. Expired and future certificates, CAs, server and chain entries, and explicit key or extended usage restrictions incompatible with client authentication are rejected. An otherwise eligible certificate can be prepared before trust is configured. This action never grants access.
5. Download individual public PEM or DER files when needed. Deleting a stored copy leaves all configured files, speaker profiles and active trust unchanged.

## Offline assignments for TB1 and TB2

Open **Offline assignments** to select an imported public CA and server certificate separately for each generation. Compare the full fingerprints before saving. To reuse a configured certificate, download and import its public copy first. A selection can be incomplete. Choose **Unassigned** and save for every affected generation before deleting a referenced certificate.

The CA slot requires a CA certificate with permission to sign certificates if key usage is present. The server slot requires a non-CA certificate with suitable key usage and server authentication when extended usage is present. Expired and future certificates remain available for review. The inventory flags expired certificates and those expiring within 30 days. A direct signature check compares the selected pair only. A missing intermediate can leave that check inconclusive.

These labels remain in SQLite. They never select a listener certificate, grant access, alter device trust or provide hardware support. The separate setup wizard and explicit startup configuration control active device access.

## Local API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/setup/device` | Read allowed speakers, address, port state and the last error code |
| POST | `/api/setup/device/authority` | Import `ca`, `certificate` and `key` once, each a Base64 encoded file |
| POST | `/api/setup/device/speakers` | Allow a speaker with `name` and the Base64 encoded `certificate` file |
| POST | `/api/setup/device/speakers/remove` | Withdraw access by `fingerprint`. The profile stays. |
| POST | `/api/setup/device/start`, `/api/setup/device/stop` | Open the port at `host` and `port`, or close it |
| GET | `/api/certificates` | Read configured and imported metadata, key match and live listener status |
| POST | `/api/certificates/inspect` | Inspect raw public certificate bytes with Content-Type `application/octet-stream` |
| POST | `/api/certificates/import` | Store the same raw public input in the inactive inventory |
| POST | `/api/certificates/batch` | Store 1–16 multipart `file` parts atomically. Requires Content-Length, up to 1,088 KiB including framing. Invalid files or a full inventory cancel the whole batch. |
| PUT | `/api/certificates/staged/{generation}` | Replace `tb1` or `tb2` selections. Both `ca` and `server` must be supplied as imported fingerprints or null. |
| GET | `/api/certificates/{fingerprint}/pem` | Export a single public PEM |
| GET | `/api/certificates/{fingerprint}/der` | Export the same certificate as DER, named `ca.der` for a CA |
| POST | `/api/certificates/{fingerprint}/profile` | Prepare a profile with JSON `{"name":"Studio"}` |
| DELETE | `/api/certificates/{fingerprint}` | Delete only an imported copy |

Fingerprint values are lowercase hexadecimal SHA-256 digests of the DER certificate. No endpoint accepts a filesystem location or exports private keys. Only the `/api/setup/device` endpoints change which speakers are trusted. They require a matching browser origin, plus the password or a direct local connection.

Run `python -m pytest -q tests/test_certificates.py` for offline tests with synthetic identities, temporary storage and an in-process ASGI client.

## Browser setup for a new installation

Open **Certificates → Private device CA**. On a clean local installation, confirm that no existing root is needed. With web authentication enabled, also enter the current administrator password. Without web authentication only a direct loopback browser with a matching origin may generate a CA. Existing configured credentials, an active device service or an existing destination prevent replacement. An existing public CA can be exported again.

The action creates a new set in the private `device-certs` directory. Only the public root is downloadable through this endpoint. Compare its SHA-256 fingerprint. Store a separate protected backup of the entire directory. This step does not enroll a speaker, open a network port or change a running device's trust. Continue with **Set up a speaker** for that. See the [independent V3 certificate setup](v3.md#dedicated-v3-https-endpoint) for generation two.
