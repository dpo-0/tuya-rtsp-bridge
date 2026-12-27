# Home Assistant Supervisor builds with context = this directory only.
# Pull app sources from GitHub at build time (or override REPO_REF).
# syntax=docker/dockerfile:1

ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base-debian:bookworm
ARG REPO_URL=https://github.com/DanEng1982/tuya-rtsp-bridge.git
ARG REPO_REF=main
# Bump APP_VERSION on every release so Docker does not reuse a stale git clone.
ARG APP_VERSION=1.2.6

FROM golang:1.23-bookworm AS engine
ARG REPO_URL
ARG REPO_REF
ARG APP_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN echo "engine ${APP_VERSION} ${REPO_REF}" \
    && git clone --depth 1 --branch "${REPO_REF}" "${REPO_URL}" repo \
    && cd repo/vendor/tuya-ipc-terminal \
    && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/tuya-ipc-terminal .

FROM ${BUILD_FROM}
ARG REPO_URL
ARG REPO_REF
ARG APP_VERSION

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl ffmpeg git python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN echo "app ${APP_VERSION} ${REPO_REF}" \
    && git clone --depth 1 --branch "${REPO_REF}" "${REPO_URL}" /tmp/repo \
    && cp /tmp/repo/requirements-docker.txt /app/requirements-docker.txt \
    && cp -a /tmp/repo/src /app/src \
    && cp -a /tmp/repo/web /app/web \
    && rm -rf /tmp/repo

RUN pip3 install --break-system-packages --no-cache-dir -r /app/requirements-docker.txt \
    || pip3 install --no-cache-dir -r /app/requirements-docker.txt

# go2rtc for the browser live view, pinned and checksummed
RUN set -eu; \
    case "$(dpkg --print-architecture)" in \
      amd64) a=amd64; s=1929e3f41bbb9dae76e0180a25271f019c66e291aef316e225fd044fbb51686c ;; \
      arm64) a=arm64; s=876cb62cd9140e8bb21db02b4539d44aed5b565bc24996cb94f8b9e87ea035f0 ;; \
      armhf) a=arm; s=f201654cb8ef20fbad5b7ab9b2c92255e985a91d1b9fc43ce49cd00cbfc180cc ;; \
      *) echo "no go2rtc for this architecture" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/AlexxIT/go2rtc/releases/download/v1.11.0/go2rtc_linux_$a"; \
    mkdir -p /app/bin; \
    curl -fsSL -o /app/bin/go2rtc "$url"; \
    echo "$s  /app/bin/go2rtc" | sha256sum -c -; \
    chmod 755 /app/bin/go2rtc

COPY --from=engine /out/tuya-ipc-terminal /app/bin/tuya-ipc-terminal
COPY run.sh /run.sh
RUN chmod 755 /app/bin/tuya-ipc-terminal /run.sh \
    && mkdir -p /data/tuya-rtsp-bridge /config/tuya-rtsp-bridge

ENV TUYA_BRIDGE_ROOT=/app \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    XDG_DATA_HOME=/data \
    XDG_CONFIG_HOME=/config \
    PATH="/app/bin:${PATH}"

EXPOSE 8787 8554 1984 8555 8555/udp
WORKDIR /data/tuya-rtsp-bridge
CMD ["/run.sh"]
