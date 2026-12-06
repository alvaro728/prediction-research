# Read-only H1 recorder. The image has no order endpoints and places no trades.
# Build and run instructions: docs/h1-recorder-host.md
FROM python:3.12-slim

WORKDIR /app
COPY requirements-recorder.txt .
RUN pip install --no-cache-dir -r requirements-recorder.txt \
    && useradd --system --uid 10001 --create-home recorder \
    && mkdir -p /data && chown recorder:recorder /data

COPY prlib/ prlib/
COPY recorder/ recorder/

USER recorder
ENV PYTHONUNBUFFERED=1
VOLUME ["/data"]

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-m", "recorder.healthcheck", "/data"]

ENTRYPOINT ["python", "-m", "recorder.record_15m"]
CMD ["--coins", "BTC,ETH,SOL", "--out", "/data", "--pre", "120", "--books", "auto", "--depth", "50"]
