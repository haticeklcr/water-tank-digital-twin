FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY fault_injection ./fault_injection

RUN useradd --create-home --uid 10001 appuser
USER appuser

ENV MQTT_HOST=mosquitto \
    MQTT_PORT=1883 \
    MQTT_CLIENT_ID=fault_injection \
    LOG_LEVEL=INFO

ENTRYPOINT ["python", "-m", "fault_injection"]
CMD ["--validate", "/app/experiments/scenarios"]
