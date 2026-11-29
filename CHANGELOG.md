# Historial de versiones del modelo

Formato: versión semántica del **modelo** (`params.yaml → modelo.version`). Cada versión publicada tiene su
tarjeta en `modelos/tarjetas/`, su GitHub Release `modelo-vX.Y.Z` y su imagen `ghcr.io/mrheberillo-ui/cenzi-mlops-api:vX.Y.Z`.

## v1.1.0 · regla de escalamiento con límites de palabra + política sensible
- Hallazgo de la auditoría de equidad: la regla de escalamiento buscaba subcadenas («molest», «engan», «robo») y
  mandaba a una persona consultas benignas como «disculpe la molestia…» o «¿cuánto es el enganche?».
  Las sondas de equidad (`data/sondas_equidad.csv`) daban 25.9 % de falsos escalamientos por regla y 5/7 grupos ≥ 0.80.
- La regla usa ahora límites de palabra (`\b`); nueva compuerta `falsos_escalamientos_regla_max = 0.10`.
- Política sensible: escalar si P(queja) + P(aclaración) ≥ umbral; el umbral se elige con probabilidades fuera de
  muestra (GroupKFold) con un presupuesto de 7 % de consultas no sensibles escaladas.

## v1.0.0 · línea base
- TF-IDF (palabras 1–2 + caracteres 2–5) + regresión logística (C = 10), umbral de confianza elegido en validación.
- Mismo modelo y misma partición que el despliegue anterior (`cenzi-despliegue`), ahora con pipeline automatizado.
- Brecha conocida: quejas/aclaraciones escaladas 87.0 % contra la meta de negocio de 95 % (compuerta en 85 %).
