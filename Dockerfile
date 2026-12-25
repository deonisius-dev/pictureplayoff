# PicturePlayoff in a container. See docker-compose.yml for the easy way to run it.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PICTUREPLAYOFF_DATA_DIR=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pictureplayoff ./pictureplayoff
RUN useradd --create-home --uid 1000 player && mkdir -p /data && chown player /data
USER player

VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/static/manifest.webmanifest', timeout=4)" || exit 1

CMD ["python", "-m", "pictureplayoff", "--host", "0.0.0.0", "--port", "8000", "--no-browser"]
