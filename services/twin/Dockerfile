FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CONFIG_PATH=/app/config/tank_params.yaml \
    MQTT_HOST=mosquitto \
    MQTT_PORT=1883 \
    MQTT_CLIENT_ID=twin \
    LOG_LEVEL=INFO

WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock

COPY --from=common wt_common ./wt_common
COPY detection.py twin_service.py ./

RUN useradd --create-home --uid 10001 appuser
USER appuser

CMD ["python", "twin_service.py"]
