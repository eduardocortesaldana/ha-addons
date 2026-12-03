ARG BUILD_FROM=python:3.12-slim
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Letra DejaVu para el PDF que el add-on genera a partir del XML (acentos y ñ)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# defusedxml: lee el XML sin DTD ni entidades; openpyxl: la tabla; fpdf2: el PDF propio;
# websocket-client: escuchar los botones de Telegram en Home Assistant; pyzipper: ZIP con cifrado AES
RUN pip install --no-cache-dir requests==2.34.2 urllib3==2.8.0 defusedxml==0.7.1 openpyxl==3.1.5 \
    fpdf2==2.8.9 fonttools==4.68.0 Pillow==12.3.0 websocket-client==1.9.2 tzdata==2025.2 \
    pyzipper==0.3.6 pycryptodomex==3.23.0

WORKDIR /app
COPY facturas ./facturas
COPY run.sh /run.sh

# El servicio corre como un usuario sin privilegios; run.sh solo ajusta permisos y le pasa el control
RUN chmod +x /run.sh && useradd --create-home --uid 10001 app

CMD ["/run.sh"]
