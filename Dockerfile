# Cloud report service: one image that serves the API and the built web UI.
# The desktop program is built separately (backend/packaging, .github/workflows).

FROM node:22-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS app
RUN pip install --no-cache-dir uv==0.11.32
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev
COPY --from=web /src/frontend/dist /app/frontend/dist

ENV TACTOVYN_MODE=cloud \
    TACTOVYN_REQUIRE_DATABASE_URL=true \
    TACTOVYN_DATA_DIR=/tmp/tactovyn \
    PATH="/app/backend/.venv/bin:$PATH"
RUN useradd --create-home --uid 10001 tactovyn
USER tactovyn
EXPOSE 10000
# The host tells the port through PORT (Render: 10000). TACTOVYN_DATABASE_URL is required.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*'"]
