FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock

COPY impairment ./impairment

RUN useradd --create-home --uid 10001 appuser
USER appuser

ENV MQTT_HOST=mosquitto \
    MQTT_PORT=1883 \
    MQTT_CLIENT_ID=network_impairment \
    CONFIG_PATH=/app/config/tank_params.yaml \
    LOG_LEVEL=INFO \
    STATS_INTERVAL_S=30

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-m", "impairment.health"]

CMD ["python", "-m", "impairment"]
