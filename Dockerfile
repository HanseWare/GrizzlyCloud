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
RUN uv sync --frozen --no-dev --no-install-project --no-managed-python
COPY backend/grizzlycloud/ backend/grizzlycloud/
RUN uv sync --frozen --no-dev --no-editable --no-managed-python

FROM python:3.13-slim
WORKDIR /app
RUN mkdir /library && chown 10001:10001 /library
COPY --from=build /app/.venv /app/.venv
COPY --from=ui /ui/dist /app/frontend/dist
COPY LICENSE THIRD_PARTY_NOTICES.md /app/
LABEL org.opencontainers.image.licenses="GPL-3.0-or-later"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8787
ENTRYPOINT ["/app/.venv/bin/python", "-m", "grizzlycloud", "--container", "--data", "/library"]
