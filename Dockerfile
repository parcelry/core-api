FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# git is needed to install parcelry-common from its tag
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY orderhub ./orderhub

RUN groupadd --gid 10001 orderhub \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin orderhub
USER 10001:10001

LABEL org.opencontainers.image.source=https://github.com/parcelry/core-api \
      org.opencontainers.image.title=core-api

EXPOSE 8000

CMD ["uvicorn", "orderhub.main:app", "--host", "0.0.0.0", "--port", "8000"]
