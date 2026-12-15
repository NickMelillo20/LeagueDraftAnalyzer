# One image, one URL: the Next.js site and the Python engine run side by side.
# The engine listens on 127.0.0.1 inside the container, so it is never reachable from the
# internet. Only the website is. The Riot API key is not needed here: crawling happens on
# your own computer, and the server only reads the finished statistics from the database.

# ---- 1. Build the website ----------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---- 2. Runtime: Python engine + the Node binary ------------------------------------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LDA_MODEL_PATH=/app/engine/models/win_model.json
WORKDIR /app

RUN pip install uv
COPY engine/pyproject.toml engine/uv.lock engine/alembic.ini /app/engine/
COPY engine/src /app/engine/src
COPY engine/migrations /app/engine/migrations
COPY engine/models /app/engine/models
RUN cd engine && uv sync --frozen --no-dev

COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=web /web/.next/standalone /app/web
COPY --from=web /web/.next/static /app/web/.next/static
COPY --from=web /web/public /app/web/public

COPY start.sh /app/start.sh
RUN sed -i 's/\r$//' /app/start.sh && chmod +x /app/start.sh

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    ENGINE_URL=http://127.0.0.1:8000
EXPOSE 10000
CMD ["/app/start.sh"]
