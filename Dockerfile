FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

# git is needed to install parcelry-common from its tag
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY orderhub ./orderhub

LABEL org.opencontainers.image.source=https://github.com/parcelry/core-api

EXPOSE 8080

CMD ["uvicorn", "orderhub.app:app", "--host", "0.0.0.0", "--port", "8080"]
