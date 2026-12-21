# Pruebas del add-on Ventas Mercado Libre

```
cd ventas_ml
python3 -m pytest -q tests
```

Solo necesitan `requests` y `pytest`. Usan piezas falsas de Mercado Libre, Nextcloud y Telegram (`conftest.py`) y no
salen a internet. `test_arranque.py` corre el add-on completo (`python -m ventas`) contra un Supervisor simulado:
opciones, liga para autorizar por Telegram y regreso de las opciones de un solo uso.

Los nombres, números de venta y direcciones de las pruebas son inventados.
