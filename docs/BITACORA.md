# Bitácora de trabajo

Registro de decisiones del pipeline. Las fechas son las del trabajo en el repositorio.

| Fecha | Decisión | Por qué |
|---|---|---|
| 29-nov-2026 | Repositorio nuevo `cenzi-mlops` a partir de `cenzi-despliegue` | Separar el pipeline MLOps/GitOps del despliegue manual anterior y conservar un historial limpio como evidencia |
| 29-nov-2026 | El modelo ya no se entrena dentro del `docker build` | La imagen debe contener exactamente el artefacto que pasó las compuertas; entrenar en el build hacía que cada imagen fuera un modelo distinto sin registro |
| 29-nov-2026 | Registro de modelos en Git (`modelos/registro.json`) además de MLflow | El historial de Git da autor, fecha y revisión por PR de cada alta y promoción; MLflow en CI es efímero (se guarda como artefacto) |
| 29-nov-2026 | `render.yaml` como estado deseado (GitOps) | Producción cambia sólo por un commit revisado; el rollback es otro commit |
| 29-nov-2026 | Misma partición por frase base que las actividades anteriores (GroupShuffleSplit, semilla 42) | Conciliar la v1.0.0 con las cifras ya reportadas; los lotes nuevos se asignan con un hash estable |
| 29-nov-2026 | Evaluación con la lógica completa de decisión (modelo + reglas + umbrales) | Las compuertas deben medir lo que el cliente recibe, no sólo la exactitud del clasificador |
| 29-nov-2026 | v1.1.0: regla con límites de palabra y política de escalamiento sensible | Auditoría de equidad con sondas: 25.9 % de falsos escalamientos por regla; brecha de quejas escaladas (87.0 % vs meta 95 %) |
| 29-nov-2026 | El umbral sensible se elige fuera de muestra, no en validación | El léxico de las reglas se ajustó con validación; medir ahí la política daba un resultado optimista (0.95 sin efecto en prueba) |
| 29-nov-2026 | Experimento SVM lineal calibrado descartado | Las compuertas lo rechazaron: F1 macro −8.2 pp contra la v1.1.0 (límite −2 pp) |
| 29-nov-2026 | v1.2.0: lote de productos nuevos + frases de contraste | Drift de vocabulario detectado por el monitoreo; el análisis de errores del rc1 mostró la ambigüedad de «límite» |
| 29-nov-2026 | Alertas con persistencia, enfriamiento, inhibición y límite de Wilson; términos emergentes como señal de drift | Con reglas ingenuas la semana simulada daba 38 notificaciones (cobertura y auditoría nocturnas ruidosas); el PSI de la confianza no superó 0.20 aunque sí hubo drift |
| 29-nov-2026 | Render con Blueprint desde URL pública y aprobación manual de cada sincronización | Sin conectar la app de GitHub a Render; la aprobación en Render queda como segunda puerta humana de la promoción |
