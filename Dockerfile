# Headless API + RTSP engine. No VLC, no desktop GUI.
# syntax=docker/dockerfile:1

FROM golang:1.23-bookworm AS engine
WORKDIR /src
COPY vendor/tuya-ipc-terminal/go.mod vendor/tuya-ipc-terminal/go.sum ./
RUN go mod download
COPY vendor/tuya-ipc-terminal/ ./
ENV CGO_ENABLED=0
RUN go build -trimpath -ldflags="-s -w" -o /out/tuya-ipc-terminal .

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 --shell /usr/sbin/nologin bridge

WORKDIR /app
COPY requirements-docker.txt /app/requirements-docker.txt
RUN pip install --no-cache-dir -r /app/requirements-docker.txt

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
    python -c "import sys,urllib.request as u; u.urlretrieve(sys.argv[1], '/app/bin/go2rtc')" "$url"; \
    echo "$s  /app/bin/go2rtc" | sha256sum -c -; \
    chmod 755 /app/bin/go2rtc

COPY src /app/src
COPY web /app/web
COPY --from=engine /out/tuya-ipc-terminal /app/bin/tuya-ipc-terminal
RUN chmod 755 /app/bin/tuya-ipc-terminal \
    && mkdir -p /data/tuya-rtsp-bridge /config/tuya-rtsp-bridge \
    && chown -R bridge:bridge /app /data /config

ENV TUYA_BRIDGE_ROOT=/app \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    XDG_DATA_HOME=/data \
    XDG_CONFIG_HOME=/config \
    PATH="/app/bin:${PATH}"

USER bridge
EXPOSE 8787 8554 1984 8555 8555/udp
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/state', timeout=3)"

WORKDIR /data/tuya-rtsp-bridge
CMD ["python", "-u", "/app/src/server.py"]
