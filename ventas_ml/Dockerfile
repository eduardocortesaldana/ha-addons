FROM python:3.12-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# requests: Mercado Libre, Telegram, Nextcloud y Home Assistant; websocket-client: escuchar los avisos de Impresión;
# tzdata: la hora de la casa en los avisos
RUN pip install --no-cache-dir requests==2.34.2 urllib3==2.8.0 websocket-client==1.9.2 tzdata==2025.2

WORKDIR /app
COPY ventas ./ventas
COPY run.sh /run.sh

# El servicio corre como un usuario sin privilegios; run.sh solo ajusta permisos y le pasa el control
RUN chmod +x /run.sh && useradd --create-home --uid 10001 app

CMD ["/run.sh"]
