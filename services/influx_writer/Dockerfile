FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock

COPY influx_writer ./influx_writer

RUN useradd --create-home --uid 10001 appuser
USER appuser

ENV MQTT_HOST=mosquitto \
    MQTT_PORT=1883 \
    MQTT_CLIENT_ID=influx_writer \
    INFLUX_URL=http://influxdb:8086 \
    LOG_LEVEL=INFO

CMD ["python", "-m", "influx_writer"]
