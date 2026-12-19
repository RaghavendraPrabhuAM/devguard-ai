# Scanner sandbox image: Semgrep + Bandit, nothing else.
# Build:  docker build -t devguard-scanner:1 infrastructure/scanner
# The worker runs it with --network none, read-only, no capabilities, non-root.
FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SEMGREP_SEND_METRICS=off \
    SEMGREP_ENABLE_VERSION_CHECK=0

RUN pip install "semgrep==1.190.0" "bandit==1.9.4" \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin scanner

USER 10001:10001
WORKDIR /src
# No ENTRYPOINT: the worker passes "semgrep ..." or "bandit ..." explicitly.
