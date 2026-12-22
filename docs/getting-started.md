# GrizzlyCloud Docker quickstart

Start with the library. You can upload and play audio without a speaker, certificates or an administrator account. The optional import below is for operators who already have a TeddyCloud server identity.

## Start the library

Use a local Docker Engine with Linux containers, Docker Compose v2 and a POSIX shell. Run the commands from the source directory containing `compose.yaml`. The first build downloads dependencies. Keep the same directory and Compose project name so every command uses the same library volume.

The default web address is `http://127.0.0.1:8787/`. If port 8787 is busy, run `export GRIZZLYCLOUD_PORT=8877` before starting and use 8877 in the browser and curl commands. Keep that setting for subsequent Compose commands. The container port stays 8787.

```sh
docker compose up --build -d --wait --wait-timeout 120
docker compose ps
docker compose port grizzlycloud 8787
curl -fsS http://127.0.0.1:8787/api/auth/status
curl -fsS -o /dev/null http://127.0.0.1:8787/api/state
```

Expect a healthy service, a binding of `127.0.0.1:8787` and `{"enabled":false,"user":null}`. The last command checks that library state loads. If startup fails, inspect `docker compose logs --tail=80 grizzlycloud`. The health check covers the web service only.

Open [Library](http://127.0.0.1:8787/#/media), upload a small MP3 or WAV you own, wait for conversion and play the result. Keep the original audio separately. See [Media library](media.md) for supported formats and limits.

**Keep this setup local.** Anyone who can reach the web service can use the library when login is off. Other users on the host and containers sharing its network may have access. Use a trusted host and network. Do not publish the web port on the LAN or put this configuration behind a public proxy.

## Stop, restart and retain the library

```sh
docker compose restart grizzlycloud
```

After the service is healthy again, reload Library. Your upload should still be there. Compose stores data in the project’s `library` volume mounted at `/library`.

- Run `docker compose stop grizzlycloud` to stop the service and `docker compose start grizzlycloud` to start it again.
- Run `docker compose down` to remove the container and network while keeping the volume. Recreate the service with `docker compose up -d --wait`.
- After changing the host port, run `docker compose up -d --wait` to apply it.

**Do not use `docker compose down -v` if you want to keep your data.** Read [Offline snapshots](snapshot.md) before moving an installation. Back up server credentials separately in protected storage. They are excluded from snapshots.

## Optional first-run import from TeddyCloud

Choose **one** of the two methods below, before creating any new certificates. Both refuse to replace an existing device identity. Import copies three files from the same TeddyCloud installation’s `certs/server` directory into GrizzlyCloud’s private volume.

| File | Contents |
| --- | --- |
| `ca-root.pem` | Public CA certificate |
| `teddy-cert.pem` | Server certificate issued directly by that CA |
| `teddy-key.pem` | Matching unencrypted RSA server private key |

Use individual PEM or DER files of at most 64 KiB each. Both certificates must be currently valid. Keep the private key outside the source tree, backups intended for sharing and web directories. Never supply the CA signing key or a speaker’s private key. Protect the volume as carefully as the original server key.

### A. Import offline without an account

Stop the service first. The one-off container reads only the staged copies and exits without starting a listener. The following staging example assumes Linux with rootful Docker and no user namespace remapping. Replace the source path with your own.

```sh
docker compose stop grizzlycloud
SOURCE_DIR=/absolute/path/to/certs/server
IMPORT_DIR="$(mktemp -d)" || exit 1
sudo chown 10001:10001 "$IMPORT_DIR" || exit 1
for file in ca-root.pem teddy-cert.pem teddy-key.pem; do
  sudo install -o 10001 -g 10001 -m 0600 "$SOURCE_DIR/$file" "$IMPORT_DIR/$file" || exit 1
done
docker compose run --rm --no-deps \
  -v "$IMPORT_DIR:/run/import:ro" grizzlycloud \
  --import-device-ca /run/import/ca-root.pem \
  --import-device-cert /run/import/teddy-cert.pem \
  --import-device-key /run/import/teddy-key.pem
```

The container runs as UID and GID 10001. It needs directory traversal and file read access. The temporary directory starts with mode `0700`. On Docker Desktop or rootless Docker, use the appropriate host sharing and ownership mapping for that container user instead of assuming host ID 10001. Keep the mount read-only and use regular files, never symbolic links. Do not make the key world-readable.

Look for `Device server certificates imported. No listener started.` Remove the three temporary copies and their private staging directory once finished. Keep the originals safe. Continue with **Verify the import** below.

### B. Import in the browser with a temporary account

Docker port forwarding can make a local browser appear to come from a different host inside the container. Sensitive setup actions then require an authenticated administrator. Use a temporary account on the same loopback address. Only the browser needs read access to the three source files.

Run this in an interactive terminal. The first command frees the web port. The second runs a foreground container with the service’s normal loopback mapping and library volume.

```sh
docker compose stop grizzlycloud
docker compose run --rm --no-deps --service-ports \
  --entrypoint /bin/sh grizzlycloud -ec '
    umask 077
    /app/.venv/bin/python -m grizzlycloud.accounts /tmp/setup.json set setup
    exec /app/.venv/bin/python -m grizzlycloud --container --data /library --accounts /tmp/setup.json
  '
```

1. Enter a unique passphrase of 15–256 characters twice at the terminal prompts. The account file contains a password hash and lives in the container’s temporary `/tmp` filesystem.
2. Open [GrizzlyCloud](http://127.0.0.1:8787/) directly on the Docker host. Sign in as `setup` with that passphrase, then open [Set up a speaker](http://127.0.0.1:8787/#/setup).
3. Enter the current password again in the setup form. Choose **Yes, keep the TeddyCloud certificates**, select the three corresponding files and click **Import certificates**.
4. After the import succeeds, stop here. Press **Ctrl+C** in the terminal and wait for the command to exit. The temporary account disappears with the container. The imported identity remains in the library volume.

## Verify the import

After either import method, return to the standard service **without login**.

```sh
docker compose up -d --wait --wait-timeout 120
curl -fsS http://127.0.0.1:8787/api/auth/status
curl -fsS http://127.0.0.1:8787/api/setup/device
```

On a fresh installation expect `"enabled":false` in authentication status. Device setup should report `"imported":true`, `"enabled":false` and `"listening":false`.

## What remains separate

Import installs the server identity only. Each speaker still needs explicit enrollment using its own public certificate. An administrator must enable access separately, and the speaker must be able to reach a dedicated device port on a controlled network. The default Compose file publishes only the local administration port. Changing `GRIZZLYCLOUD_PORT` moves that web address and does not publish a device port. For future protected setup changes, repeat the temporary account launch or configure [administrator access](admin-access.md).

To use a separate speaker port and optionally retrieve original audio, follow [mixed local and original playback](cloud.md#mixed-local-and-original-playback). The overlay needs a private upstream directory. The base stack runs without it.
