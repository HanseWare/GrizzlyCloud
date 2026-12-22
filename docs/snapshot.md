# Offline operational backup and recovery

Use `python -m grizzlycloud.snapshot` for private recovery of a stopped GrizzlyCloud installation. This CLI has no web endpoint. The [portable library ZIP](operations.md#backups-and-migration) remains the option for transferring selected library data or merging records.

## Create and verify

1. Stop GrizzlyCloud and all other writers to the library. Finish or cancel pending jobs first. Keep the data directory private. Check that the library passes the application health scan before shutdown.
2. Use the same GrizzlyCloud release for creation, verification and recovery. Choose an existing private backup directory outside the data directory, on a filesystem that supports hard links. Select a new archive filename. Use encrypted local storage for staging and allow roughly three times the library size in free space.
3. Run the following commands in a terminal with hidden input. Substitute your own paths. Omit `--accounts` to exclude the administrator file. The tool never searches for account files.

```sh
python -m grizzlycloud.snapshot create /private/library /backup/library.bcs --accounts /private/admin.json
python -m grizzlycloud.snapshot verify /backup/library.bcs
```

Choose a long, unique passphrase of at least 15 characters and keep a recovery copy separately. The CLI asks twice during creation. There is no recovery key or password reset. Verification authenticates the complete archive and performs a trial restore in private temporary storage. It never starts the restored installation. The reported count covers referenced media and image files, excluding the database and settings.

The archive uses the [cryptography library](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/#cryptography.hazmat.primitives.ciphers.modes.GCM) for AES-256-GCM authenticated encryption and scrypt for passphrase derivation. A random salt and nonce are generated per archive. The maximum stored payload is 32 GiB with at most 100,000 entries. Creation and recovery temporarily use plaintext files inside private staging directories. Verification uses the system temporary directory. Protect these locations and inspect them for incomplete staging data after abrupt power loss. Normal completion and handled failures remove the staging directory.

## Restore

```sh
python -m grizzlycloud.snapshot restore /backup/library.bcs /private/recovered
```

The parent directory must exist. The destination itself must **not exist**, even as an empty directory. The tool authenticates the snapshot before parsing it, rebuilds a clean database in a sibling staging directory and checks referenced SHA-256 digests. Only explicitly recognized filenames and paths reconstructed from validated database IDs are written. After successful verification a directory rename publishes the new library. Existing installations are never merged or replaced.

Review permissions before starting the recovered service. If accounts were included, select the restored file explicitly.

```sh
python -m grizzlycloud --data /private/recovered --accounts /private/recovered/accounts.json
```

If the recovered [administration rules](admin-access.md) require HTTPS, also supply the [separate administration TLS flags](admin-https.md) and credentials. Start on loopback. Verify sign-in, library health, catalog, assignments and playback before reconnecting devices or enabling outbound services. A restored account file alone does not activate authentication.

## Contents and exclusions

| Included | Deliberately excluded or reset |
| --- | --- |
| Current SQLite records for titles, metadata, folders, tags, Flex, local flags, playback history, progress, notifications and job history | Raw source database pages, source SQL definitions, unknown tables, temporary jobs and pending next-tag assignments |
| Referenced TAF files, media covers and tag images | Orphan files, upload staging, device and firmware caches, logs and other miscellaneous files |
| Speaker pseudonyms, saved profiles, settings deliveries and local speaker models | Private keys, device identity files, certificate inventories, trust stores, CA directories and upstream routes |
| Local and downloaded catalog entries, edits, images, database image cache, manual links, observations and catalog snapshots | Custom catalog source, validators and automatic network refresh or cover downloads. Review those settings before enabling them again. |
| General and encoding preferences, `logging.json` and `admin-access.json` when present | `integrations.json`, MQTT and webhook credentials, browser extension packages, runtime sessions, environment variables, CLI arguments and browser-local preferences |
| Optional administrator names and Argon2id password hashes restored as `accounts.json` | Plaintext passwords, session cookies and private credential files |

The snapshot contains private content, identifiers, event details and potentially sensitive user-entered metadata. The allowlist excludes credential stores. It cannot identify secrets manually embedded in titles, image URLs, audio or arbitrary user data. Keep key material, external integration settings and service startup instructions in a separate protected recovery system.

## Failure handling

The tool refuses linked files, symbolic links, junctions, traversal components, database sidecars, incompatible table layouts, broken references and missing or modified assets. A database modification check can catch concurrent writes but cannot guarantee a stopped service. If sidecars remain, allow SQLite to recover through a normal controlled startup and clean shutdown before retrying. Never discard a journal or WAL by hand. Preserve the original backup and data directory on failure.

Run `pytest tests/test_snapshot.py tests/test_management.py` for the synthetic round-trip, exclusion, corruption, unsafe-path and existing portable archive tests.
