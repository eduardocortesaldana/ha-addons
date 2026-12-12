#!/usr/bin/env bash
# Arranque del add-on: /data (memoria y opciones) y /media los monta el Supervisor como root. Prepara la
# carpeta donde Home Assistant deja lo que llega por Telegram, levanta CUPS (solo dentro del add-on) y le pasa
# el control al servicio, que corre como un usuario sin privilegios.
set -e
mkdir -p /data /media/impresion/entrada /run/cups
chown -R app:app /data /media/impresion
chmod 750 /media/impresion /media/impresion/entrada
# CUPS en primer plano, con sus errores en el registro del add-on (sin el aviso de cada trabajo de que no hay
# D-Bus, que es normal en un contenedor)
/usr/sbin/cupsd -f 2> >(grep --line-buffered -v "Failed to connect to system bus" >&2) &
for _ in $(seq 1 50); do
    [ -S /run/cups/cups.sock ] && break
    sleep 0.2
done
[ -S /run/cups/cups.sock ] || { echo "CUPS no arrancó"; exit 1; }
exec setpriv --reuid=app --regid=app --init-groups -- env HOME=/home/app python -m impresion.addon
