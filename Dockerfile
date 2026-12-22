FROM --platform=$BUILDPLATFORM debian:trixie-slim AS converter
ARG BUILDARCH
ARG TARGETARCH
WORKDIR /sources
RUN set -eu; extra=""; \
    case "$BUILDARCH-$TARGETARCH" in \
      amd64-arm64) extra="gcc-aarch64-linux-gnu libc6-dev-arm64-cross" ;; \
      arm64-amd64) extra="gcc-x86-64-linux-gnu libc6-dev-amd64-cross" ;; \
    esac; \
    apt-get update && apt-get install -y --no-install-recommends \
      gcc libc6-dev make pkg-config xz-utils nasm gpg gpgv $extra
ADD --checksum=sha256:1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433 https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz ./
ADD --checksum=sha256:8c0bf6017492434e11766c6cc841b30e4a6b31e896eaf813de0acd05757fd50e https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz.asc ./
ADD --checksum=sha256:397b3becedcd5a98769967ff1ff8501ddc89f8368b8f766e4701377d7dbaabe5 https://ffmpeg.org/ffmpeg-devel.asc ./
ADD --checksum=sha256:6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1 https://downloads.xiph.org/releases/opus/opus-1.6.1.tar.gz ./
COPY build-audio.sh ./
RUN --network=none sh build-audio.sh && chmod -R a+rX /sources

FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/tsconfig.json frontend/vite.config.ts frontend/index.html ./
COPY frontend/public/ public/
COPY frontend/src/ src/
RUN npm run build

FROM python:3.13-slim AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.19
COPY pyproject.toml uv.lock ./
RUN uv sync --no-binary-package imageio-ffmpeg --frozen --no-dev --no-install-project --no-managed-python
COPY backend/grizzlycloud/ backend/grizzlycloud/
RUN uv sync --no-binary-package imageio-ffmpeg --frozen --no-dev --no-editable --no-managed-python

FROM python:3.13-slim
WORKDIR /app
RUN mkdir /library && chown 10001:10001 /library
COPY --from=build /app/.venv /app/.venv
COPY --from=converter /out/ffmpeg /usr/local/bin/ffmpeg
COPY --from=converter /sources/ /usr/share/grizzlycloud/audio-sources/
ENV IMAGEIO_FFMPEG_EXE=/usr/local/bin/ffmpeg
RUN test -z "$(find /app/.venv -path '*/imageio_ffmpeg/binaries/ffmpeg*' -print -quit)" \
    && sha256sum -c /usr/share/grizzlycloud/audio-sources/BINARY.sha256 \
    && ffmpeg -L 2>&1 | grep -q 'Lesser General Public License'
COPY --from=ui /ui/dist /app/frontend/dist
COPY LICENSE THIRD_PARTY_NOTICES.md /app/
LABEL org.opencontainers.image.licenses="GPL-3.0-or-later"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8787
ENTRYPOINT ["/app/.venv/bin/python", "-m", "grizzlycloud", "--container", "--data", "/library"]
