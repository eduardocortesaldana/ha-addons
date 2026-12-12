FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    TZ=America/Mexico_City

WORKDIR /opt/facturador

# Dependencias de Python y solo el Chromium sin pantalla (con sus librerías del sistema)
COPY requirements.txt .
RUN pip install -r requirements.txt \
 && playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /root/.cache

COPY app ./app

CMD ["python3", "-m", "app"]
