FROM python:3.12-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# CUPS con los filtros que convierten PDF y fotos al formato de la impresora (la Brother no recibe PDF).
# Sin avahi ni cups-browsed: no busca ni anuncia impresoras en la red. poppler-utils: pdfinfo cuenta páginas.
RUN apt-get update && apt-get install -y --no-install-recommends \
        cups cups-client cups-filters ghostscript poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# websocket-client: escuchar lo que llega al bot de Telegram en Home Assistant; Pillow: pasar las fotos a una hoja PDF;
# pypdf: acomodar cada página en la hoja cuando se escoge orientación vertical u horizontal
RUN pip install --no-cache-dir requests==2.34.2 urllib3==2.8.0 websocket-client==1.9.2 tzdata==2025.2 \
    Pillow==12.3.0 pypdf==6.21.4

# CUPS solo para el add-on; sus errores salen en el registro del add-on
COPY cupsd.conf /etc/cups/cupsd.conf
RUN sed -i -E 's|^#?ErrorLog .*|ErrorLog stderr|' /etc/cups/cups-files.conf \
    && grep -q '^ErrorLog stderr' /etc/cups/cups-files.conf || echo 'ErrorLog stderr' >> /etc/cups/cups-files.conf

WORKDIR /app
COPY impresion ./impresion
COPY run.sh /run.sh

# El servicio corre como un usuario sin privilegios; está en lpadmin para poder armar la cola de impresión
RUN chmod +x /run.sh && useradd --create-home --uid 10001 --groups lpadmin app

CMD ["/run.sh"]
