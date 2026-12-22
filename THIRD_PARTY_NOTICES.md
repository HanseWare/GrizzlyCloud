# Third-party notices

GrizzlyCloud's frontend and backend are licensed under
[GPL-3.0-or-later](LICENSE). Each third-party component retains its own
copyright and license terms. This inventory covers the locked source build.
Keep original notices when redistributing an assembled build. The source
repository does not need to include downloaded packages, generated bundles,
fonts or executables.

## Browser assets

The production build includes the following components. Versions come from
`frontend/package-lock.json` and the installed package manifests.

| Component | Version | Attribution and terms |
| --- | --- | --- |
| [Manrope](https://github.com/googlefonts/manrope) via @fontsource-variable/manrope | 5.3.2 | Copyright 2019 The Manrope Project Authors, SIL OFL 1.1 |
| [Lucide](https://lucide.dev/license) via lucide-vue-next | 0.577.0 | Lucide Contributors, ISC. Portions from Feather by Cole Bemis, MIT |
| [Vue](https://github.com/vuejs/core) runtime-core, runtime-dom, reactivity and shared | 3.5.48 | MIT |
| Vue Router / Pinia | 4.6.5 / 3.0.4 | MIT |
| Vue I18n and @intlify/core-base, message-compiler and shared | 11.5.3 | MIT |
| Reka UI | 2.12.0 | MIT, with separate upstream NOTICE |
| class-variance-authority | 0.7.1 | Apache-2.0 |
| clsx / Tailwind CSS | 2.1.1 / 4.3.5 | MIT |
| [Swagger UI](https://github.com/swagger-api/swagger-ui) via swagger-ui-dist | 5.36.0 | SmartBear Software Inc., Apache-2.0 and accompanying bundle notices |

Reproduce the notices from the repository root with Node.js 22 and npm.

```sh
cd frontend
npm ci
npm run build
```

The Vite plugin in `frontend/vite.config.ts` collects packages contributing
JavaScript to the output, adds the font and stylesheet packages, and writes
the installed license texts and notices to `dist/notices.txt`. A missing
package license stops the build. Swagger UI is copied separately. Keep
`dist/swagger/LICENSE`, `dist/swagger/NOTICE` and
`dist/swagger/swagger-ui-bundle.js.LICENSE.txt` alongside its JS and CSS.
Check those files and refresh this inventory after dependency or asset changes.
Review new static files and prebundled dependencies separately because the
module graph cannot identify every embedded work.

## Python runtime

The following versions are pinned by `uv.lock`. The table groups the runtime
packages by declared license. Recheck platform-specific contents for each
release. In a fresh checkout with Python 3.13 and uv, inspect the package
metadata using the same source-only selection for the ImageIO wrapper as the
container build.

```sh
uv sync --frozen --no-dev --no-binary-package imageio-ffmpeg
uv run --no-sync python - <<'PY'
from importlib.metadata import distributions

for dist in sorted(distributions(), key=lambda d: d.name.lower()):
    meta = dist.metadata
    terms = meta.get("License-Expression") or meta.get("License") or [
        item for item in meta.get_all("Classifier", []) if item.startswith("License ::")
    ]
    print(dist.name, dist.version, terms, meta.get_all("License-File", []))
PY
```

| Declared terms | Packages |
| --- | --- |
| MIT | aiosqlite 0.22.1, alembic 1.20.1, annotated-doc 0.0.7, annotated-types 0.8.0, anyio 4.16.0, argon2-cffi 25.1.0, argon2-cffi-bindings 26.2.0, attrs 26.1.0, fastapi 0.168.4, mako 1.4.3, pydantic 2.14.4, pydantic-core 2.50.5, sqlalchemy 2.0.59, tinytag 2.3.4, typing-inspection 0.4.5 |
| MIT-0 | cffi 2.1.1 |
| MIT-CMU | pillow 13.0.0 |
| MIT AND PSF-2.0 | greenlet 3.5.6 |
| PSF-2.0 | aiohappyeyeballs 2.7.1, typing-extensions 4.16.0 |
| BSD-3-Clause | click 8.5.1, h11 0.16.0, httpcore 1.0.9, httpx 0.29.0, idna 3.22, markupsafe 3.0.4, protobuf 7.37.1, pycparser 3.12, starlette 1.11.2, uvicorn 0.58.0 |
| BSD-2-Clause | imageio-ffmpeg 0.8.2 (Python wrapper) |
| Apache-2.0 | aiosignal 1.4.0, frozenlist 1.8.0, multidict 7.3.0, opentelemetry-api 1.46.2, propcache 0.5.4, python-multipart 0.0.37, yarl 1.25.1 |
| Apache-2.0 AND MIT | aiohttp 3.14.5 |
| Apache-2.0 OR BSD-3-Clause | cryptography 51.0.1 |
| EPL-2.0 OR BSD-3-Clause | paho-mqtt 2.2.0 |
| MPL-2.0 | certifi 2026.11.20 |

## Container audio converter

The Linux AMD64 and ARM64 images include a standalone converter at
`/usr/local/bin/ffmpeg`. GrizzlyCloud runs it as a subprocess. The Python
wrapper uses `IMAGEIO_FFMPEG_EXE` to select this file. Both dependency
installation steps build the wrapper from its source distribution. The
final image build checks for unexpected FFmpeg executables in the wrapper
directory, verifies the converter checksum and checks its license output.

| Component | Build and license | Included files |
| --- | --- | --- |
| [FFmpeg 9.1](https://ffmpeg.org/download.html) | LGPL-2.1-or-later, with GPL, nonfree and version 3 options disabled | `ffmpeg-9.1.tar.xz`, `FFMPEG-LGPL-2.1`, `FFMPEG-LICENSE.md`, `FFMPEG-CONFIG.h` |
| [Opus 1.6.1](https://opus-codec.org/downloads/) | [BSD-3-Clause](https://opus-codec.org/license/), statically linked into the converter | `opus-1.6.1.tar.gz`, `OPUS-COPYING` |

Each image carries these files and `build-audio.sh` under
`/usr/share/grizzlycloud/audio-sources/`. The repository's `Dockerfile`
pins the download checksums and specifies the toolchain. The build script
checks the FFmpeg release signature using the included `ffmpeg-9.1.tar.xz.asc`
and `ffmpeg-devel.asc`, and requires signer fingerprint
`FCF986EA15E6E293A5644F10B4322F04D67658D8`. Both source archives are
checksum-pinned. Compilation runs without network access.

### Extract and verify the audio sources

Set `IMAGE` to the image reference or digest for the platform under review.
In a fresh directory, use a POSIX shell with Docker, awk and sha256sum.
[`docker create`](https://docs.docker.com/reference/cli/docker/container/create/)
leaves the container stopped while
[`docker cp`](https://docs.docker.com/reference/cli/docker/container/cp/)
copies the sources and executable. This does not start the service.

```sh
(
  set -eu
  cid=$(docker create "${IMAGE:?Set IMAGE to the GrizzlyCloud image reference}")
  trap 'docker rm "$cid" >/dev/null' EXIT
  docker cp "$cid:/usr/share/grizzlycloud/audio-sources" ./audio-sources
  docker cp "$cid:/usr/local/bin/ffmpeg" ./audio-sources/ffmpeg
  cd audio-sources
  sha256sum -c SHA256SUMS
  awk '{print $1 "  ffmpeg"}' BINARY.sha256 | sha256sum -c -
  grep -F '#define FFMPEG_LICENSE "LGPL version 2.1 or later"' FFMPEG-CONFIG.h
)
```

`SHA256SUMS` covers the source archives. `BINARY.sha256` records the installed
path, so the second check substitutes the extracted filename. Compare the
archive hashes against the matching release's `Dockerfile` for an independent
reference. Preserve the license and attribution files with redistributed
copies. See [FFmpeg's licensing guidance](https://ffmpeg.org/legal.html).

## Distributing builds and container images

- The browser bundle includes Apache-2.0 code from class-variance-authority.
  The server also uses Apache-2.0 libraries. The [Apache Software Foundation
  guidance](https://www.apache.org/licenses/GPL-compatibility.html) explains
  how Apache-2.0 code can be included in GPLv3 works. Retain the applicable
  license texts, copyright notices and attribution notices for these components.
- Preserve the project license, the generated browser notices, package license
  files and upstream copyright notices. Inspect the final filesystem for
  missing texts, vendored libraries, native extensions, the Python runtime,
  system packages and the base image. Archive a component inventory for each
  image digest and platform.
- Development installations may use a platform-specific imageio-ffmpeg wheel
  with a different executable. Check its `-version`, `-buildconf` and `-L`
  output, dependencies, licenses and corresponding sources separately before
  redistribution. The converter inventory above applies to the Docker build.
- For each released binary, provide the corresponding source materials required
  by its license, including applicable patches, configuration and build scripts.
  Keep a durable link from each release to the matching sources and license
  texts. A lockfile alone does not supply these materials. Check the
  [GPL version 3 distribution terms](https://opensource.org/license/gpl-3.0)
  and the terms of each separately distributed component.
