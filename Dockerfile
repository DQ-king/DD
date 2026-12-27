FROM node:22-bookworm-slim AS web
WORKDIR /ui
COPY apps/web/ .
RUN --mount=type=secret,id=buildca \
    if [ -f /run/secrets/buildca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/buildca; fi && \
    npm ci --no-fund --no-audit && npm run build && \
    rm -rf /ui/node_modules /root/.npm

FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" UV_LINK_MODE=copy
RUN --mount=type=secret,id=buildca \
    if [ -f /run/secrets/buildca ]; then export PIP_CERT=/run/secrets/buildca; fi && \
    useradd --no-create-home -u 10001 seal && pip install --no-cache-dir uv==0.13.9
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=buildca \
    if [ -f /run/secrets/buildca ]; then export SSL_CERT_FILE=/run/secrets/buildca; fi && \
    uv sync --frozen --no-dev --no-cache
RUN --mount=type=bind,source=.,target=/src \
    --mount=type=bind,from=web,source=/ui/dist,target=/static \
    mkdir -p apps/web && cp -R /static apps/web/dist && \
    cp -R /src/backend /src/alembic.ini . && chmod -R a+rX backend apps alembic.ini pyproject.toml
USER seal
EXPOSE 8000
CMD ["uvicorn","backend.api:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log"]
