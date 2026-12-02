FROM ghcr.io/home-assistant/base:latest

ARG BUILD_VERSION=0.1.1
ARG BUILD_ARCH=local

LABEL \
  io.hass.version="${BUILD_VERSION}" \
  io.hass.type="app" \
  io.hass.arch="${BUILD_ARCH}" \
  org.opencontainers.image.source="https://github.com/aoliveira07/tecnohead-presenca" \
  org.opencontainers.image.description="TecnoHead Presença para Home Assistant"

RUN apk add --no-cache python3 py3-pip

COPY requirements.txt /requirements.txt
RUN python3 -m pip install --no-cache-dir --break-system-packages -r /requirements.txt

COPY app /app/app
COPY web /app/web
COPY run.sh /run.sh
RUN chmod +x /run.sh

WORKDIR /app
ENV PYTHONPATH=/app \
    APP_VERSION="${BUILD_VERSION}" \
    APP_PORT="8099" \
    APP_ENFORCE_INGRESS="true"

CMD ["/run.sh"]

