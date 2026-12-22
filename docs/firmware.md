# Private V1 firmware store

Firmware delivery can change installed device software. It is off by default. This repository includes no firmware. Only use images authorized for the exact target device. Obtain the expected SHA-256 digest, slot, source version and target version from a trusted independent record. GrizzlyCloud checks the digest and the operator's version declarations. It cannot determine hardware compatibility, verify a manufacturer's signature or infer versions from the opaque bytes.

## Stage a local file

The offline helper accepts a previously obtained file and an expected digest. It does not configure a route, contact a server, change a profile or initiate delivery.

```sh
python -m grizzlycloud.device_firmware --data <existing-data-directory> --sha256 <expected-lowercase-sha256> <authorized-file>
```

It accepts a regular file of 1 byte to 16 MiB and writes the verified bytes atomically under `firmware-v1/<sha256>.bin` in the private data directory. Keep this directory outside the web root and restrict access to the operator and service account. These files are separate from media, administration downloads and library backups. Remove unused files manually while the service is stopped.

## Pin an existing operator route

The optional `ota_images` array belongs to an existing speaker route in the [private upstream policy](cloud.md). Each entry requires these fields.

| Field | Meaning |
| --- | --- |
| `slot` | V1 slot number, 2 through 6 |
| `current` | Exact decimal current version reported in the device's `cv` query |
| `version` | Operator-declared target version, strictly greater than `current` |
| `source` | `local` for the staged store or `cache` for pinned upstream retrieval |
| `sha256` | Expected digest as 64 lowercase hexadecimal characters |

Both version values are unsigned 32-bit integers. Configure 1–32 entries and a single rule for each slot and current version. A route with this array restricts all V1 OTA requests to the allowlist. It never falls back to unrestricted delivery. Removing the array restores the original streaming behavior, so disable delivery first when retiring the store.

The configured route must already pass its normal credential and speaker identity checks. Both the operator and the speaker profile must permit forwarding, OTA checks and delivery. A check-only profile cannot open a private file or fill this cache. Payloads are returned only in response to a matching device request. A missing match, a range request, a mismatched fingerprint, invalid bytes or denied delivery yields HTTP 304. A blocked speaker can also be denied by the device listener before OTA routing.

A `local` rule performs no upstream OTA request. A `cache` rule uses the route's existing HTTPS client on a cache miss. The server buffers a complete, bounded binary response with explicit length and identity encoding and checks its SHA-256 before storing or serving it. Cache filenames are scoped by speaker fingerprint, origin, slot, versions and digest. The route's `cache_seconds` determines freshness. Expired and damaged files are never used as fallback. Each request rechecks permissions and file integrity.

Tests use synthetic data, an in-memory device app and an in-memory upstream. They do not model vendor image signatures, physical installation, power failures or recovery.
