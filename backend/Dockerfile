# File Path: backend/Dockerfile
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.4

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# Fail closed: a container started without APP_ENV runs the production settings checks and refuses example
# secrets. docker compose sets APP_ENV from .env (development in .env.example), which overrides this.
# Outside the image, an unset APP_ENV still means development with a warning (known defect MS-D37).
ENV APP_ENV=production

WORKDIR /app

# requirements.lock pins every package with hashes; regenerate it with pip-compile (see README).
COPY requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /app/requirements.lock

COPY app /app/app
COPY alembic /app/alembic
COPY alembic.ini /app/alembic.ini

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
