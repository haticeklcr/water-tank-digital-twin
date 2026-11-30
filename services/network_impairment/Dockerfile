FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY impairment ./impairment

RUN useradd --create-home --uid 10001 appuser
USER appuser

ENV MQTT_HOST=mosquitto \
    MQTT_PORT=1883 \
    MQTT_CLIENT_ID=network_impairment \
    LOG_LEVEL=INFO \
    STATS_INTERVAL_S=30

CMD ["python", "-m", "impairment"]
