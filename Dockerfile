# syntax=docker/dockerfile:1
# One image for every run: this laptop, and later the Sim Hours sandbox (linux/amd64).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
RUN apt-get -o Acquire::Retries=8 update \
 && apt-get -o Acquire::Retries=8 install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --disable-pip-version-check --root-user-action=ignore --retries 10 --timeout 120 \
    --require-hashes -r requirements.txt

FROM base AS test
COPY requirements-dev.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --disable-pip-version-check --root-user-action=ignore --retries 10 --timeout 120 \
    --require-hashes -r requirements-dev.txt
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
COPY . .
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

# Aider is the coding harness. It keeps its own environment, because its libraries differ from the harness's.
FROM base AS aider
COPY requirements-aider.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m venv /opt/aider && /opt/aider/bin/pip install -q --disable-pip-version-check --retries 10 --timeout 120 \
    --require-hashes -r requirements-aider.txt

FROM base AS runtime
COPY --from=aider /opt/aider /opt/aider
COPY src ./src
COPY scripts ./scripts
RUN useradd --uid 10001 --create-home harness && mkdir -p /data && chown harness:harness /data
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 SIMHOURS_WORKDIR=/data
USER harness
VOLUME ["/data"]
EXPOSE 8080
ENTRYPOINT ["python", "-m", "harness"]
