# Semana de operación simulada · 23 al 29 de noviembre de 2026

`python -m operacion.simular_operacion --modelo-inicial <v1.1.0.joblib> --modelo-nuevo <v1.2.0.joblib>`
levanta la API real (uvicorn) con los artefactos publicados en los Releases `modelo-v1.1.0` y `modelo-v1.2.0`
y le envía tráfico sintético por HTTP con reloj simulado (ventanas de 5 min). Después,
`python -m operacion.graficas` produce las figuras de esta carpeta.

| Archivo | Contenido |
|---|---|
| `resumen.json` | Métricas de la semana, por día y por periodo (antes del lanzamiento, drift con v1.1.0, con v1.2.0) |
| `ventanas_5min.csv` | Las 2 016 ventanas con todas las métricas de monitoreo y las alertas activas |
| `alertas.csv` | Notificaciones (inicio de la condición, notificación, resolución, runbook) |
| `incidentes.json` | INC-01 caída del proceso · INC-02 drift de vocabulario |
| `comparacion_alertas.json` | Reglas ingenuas frente a reglas con persistencia, enfriamiento, inhibición y Wilson |
| `bitacora_api_muestra.jsonl` | 500 registros de auditoría reales de la API (texto enmascarado, huella, versión y SHA del modelo) |
| `escaladas_para_etiquetar_muestra.csv` | Muestra de las consultas que se exportaron para etiquetar (RB-03) |

Resultados principales: 32 876 consultas; disponibilidad 99.94 %; acierto real en lo respondido 95.8 %;
caída detectada en la misma ventana y recuperada en 5 min; drift detectado 7 h 25 min después del lanzamiento;
con la v1.2.0 las consultas de productos nuevos resueltas pasan de 27.2 % a 39.5 % y la cobertura de 49.3 % a 52.6 %;
7 notificaciones frente a 38 de reglas ingenuas.
