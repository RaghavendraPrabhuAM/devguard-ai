# DevGuard backend image: one image, three roles (api, worker, migrate), chosen by the command.
#   docker build -t devguard-backend backend
# Semgrep and Bandit are installed here because in production the worker runs them in-process
# (SCANNER_MODE=local) inside this hardened, non-root container. Mounting the Docker socket
# into the worker to start sandbox containers would give it root on the host. See
# docs/phase-10-deployment.md.

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
COPY pyproject.toml ./
COPY app ./app
RUN pip install .

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SEMGREP_SEND_METRICS=off \
    SEMGREP_ENABLE_VERSION_CHECK=0 \
    ENVIRONMENT=production \
    SCANNER_MODE=local
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin devguard
COPY --from=build /opt/venv /opt/venv
WORKDIR /srv
COPY alembic.ini ./
COPY migrations ./migrations
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=4).status != 200)"]
# --forwarded-allow-ips is left at its default (127.0.0.1): the app reads X-Forwarded-For
# itself, trusting exactly TRUSTED_PROXY_HOPS proxies (Nginx = 1).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-server-header"]
