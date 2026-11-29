# Historial de versiones del modelo

Formato: versión semántica del **modelo** (`params.yaml → modelo.version`). Cada versión publicada tiene su
tarjeta en `modelos/tarjetas/`, su GitHub Release `modelo-vX.Y.Z` y su imagen `ghcr.io/mrheberillo-ui/cenzi-mlops-api:vX.Y.Z`.

## v1.0.0 · línea base
- TF-IDF (palabras 1–2 + caracteres 2–5) + regresión logística (C = 10), umbral de confianza elegido en validación.
- Mismo modelo y misma partición que el despliegue anterior (`cenzi-despliegue`), ahora con pipeline automatizado.
- Brecha conocida: quejas/aclaraciones escaladas 87.0 % contra la meta de negocio de 95 % (compuerta en 85 %).
