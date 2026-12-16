# PartsDesk backend image: the API (uvicorn) and the background worker run from the same image.
# Built from the project folder (it needs db/migrations too):  see docker-compose.app.yml
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Runs as an ordinary user, never as root
RUN useradd --create-home --uid 10001 partsdesk

WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

COPY backend/ /app/backend/
COPY db/ /app/db/
RUN mkdir -p /app/uploads /app/data && chown partsdesk /app/uploads

USER partsdesk
EXPOSE 8000

# --proxy-headers: behind Caddy, the visitor's address comes from X-Forwarded-For (rate limits, audit log).
# The API port is only reachable inside the Docker network, so trusting the proxy header is safe here.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
