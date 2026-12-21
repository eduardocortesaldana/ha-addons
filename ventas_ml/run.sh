#!/usr/bin/env bash
# Arranque del add-on: /data (memoria y opciones) lo monta el Supervisor como root; se le entrega al usuario sin
# privilegios y el servicio corre como él.
set -e
mkdir -p /data
chown -R app:app /data
exec setpriv --reuid=app --regid=app --init-groups -- env HOME=/home/app python -m ventas.addon
