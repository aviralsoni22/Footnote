# Not built or tried yet (25 Dec 2026).
# The server. From the main folder:  docker build -t footnote backend
# .dockerignore lets in only the app itself: no .env, data or tests.
FROM python:3.13-slim AS build
WORKDIR /srv/backend
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache

FROM python:3.13-slim
RUN useradd --uid 10001 --no-create-home footnote
WORKDIR /srv/backend
COPY --from=build /srv/backend/.venv .venv
COPY app app
USER footnote
ENV PATH=/srv/backend/.venv/bin:$PATH PYTHONUNBUFFERED=1
# Most hosts choose the port and say so in PORT. "exec" lets the server hear a request to stop.
# STOP_SECONDS is how long running answers may take to finish. See app/config.py.
CMD ["sh", "-c", "exec uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-graceful-shutdown ${STOP_SECONDS:-120} --no-server-header --no-access-log"]
