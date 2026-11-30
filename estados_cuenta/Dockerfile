ARG BUILD_FROM=python:3.12-slim
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers

# pdftotext (poppler) para leer el periodo de los PDF; qpdf para abrir los que traen contraseña
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils qpdf \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir requests==2.34.2 urllib3==2.8.0 PyYAML==6.0.3 tzdata==2025.2 playwright==1.63.0

# Navegador sin cabeza para los bancos que mandan una liga a su portal (Hey): solo el "headless shell" de
# Chromium, con sus librerías del sistema. Queda en /opt/pw-browsers, legible para el usuario sin privilegios.
RUN playwright install --with-deps --only-shell chromium \
    && chmod -R a+rX /opt/pw-browsers \
    && rm -rf /var/lib/apt/lists/* /root/.cache

WORKDIR /app
COPY estados ./estados
COPY run.sh /run.sh

# El servicio corre como un usuario sin privilegios; run.sh solo ajusta permisos y le pasa el control
RUN chmod +x /run.sh && useradd --create-home --uid 10001 app

CMD ["/run.sh"]
