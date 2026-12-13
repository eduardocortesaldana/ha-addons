# Pruebas del add-on Impresión

## Las de siempre (rápidas, sin impresora)

```
cd impresion
python3 -m pytest -q tests
```

Usan piezas falsas (Home Assistant, CUPS y Nextcloud) y archivos hechos a mano (`muestras.py`). Algunas necesitan
`pdfinfo`, `gs`, `pdftoppm`, `qpdf`, Pillow y pypdf; si faltan, se saltan. Las de orientación ven hacia dónde quedó cada
página con `muestras.forma` (un marco y un cuadro negro en la esquina de arriba a la izquierda).

## El ensayo completo (con un CUPS de verdad)

Para cambios en la conversión o en cómo se manda a la impresora. Necesita CUPS y cups-filters instalados, root
para levantar `cupsd` y un usuario del grupo `lpadmin` (como `app` dentro del add-on):

1. `cupsd -f` con el `cupsd.conf` del add-on.
2. `brother_simulada.py PUERTO SALIDA CONTROL.json`: contesta como la Brother MFC-T910DW de la casa (con su
   respuesta real, en `datos/brother_mfc_t910dw.ipp`) y guarda lo que le llega.
3. `ensayo_cups.py PUERTO CARPETA SALIDA CONTROL.json`, como el usuario de `lpadmin`: manda PDF, fotos y PNG, y
   revisa formato, gris, páginas, papel, doble cara, orientación, «sin papel», cancelar e impresora apagada.

`ha_simulado.py` hace de Home Assistant (acciones de Telegram y websocket) para correr el add-on completo
(`python -m impresion.addon`) contra él.
