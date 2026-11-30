# Runbooks de operación de Cenzi

Cada alerta de `monitoreo/alertas.yaml` apunta a uno de estos runbooks. Los pasos marcados **(auto)** los ejecuta
el sistema; el resto los hace la persona de guardia.

## RB-01 · Reiniciar o revertir (AL-DISP-01, disponibilidad < 99.5 % en 1 h)
1. **(auto)** Si el proceso no responde, la plataforma lo reinicia con el mismo artefacto (en Render, el health
   check `/ready`; en la simulación, el monitor relanza uvicorn).
2. Revisar `/version`: si la caída coincide con una promoción reciente, revertir:
   `python -m pipeline.registrar revertir` en un PR, o dejar que el **rollback automático** de
   *GitOps · Despliegue* lo haga si la verificación posterior al despliegue falla.
3. Registrar el incidente (inicio, detección, recuperación, causa) en la bitácora.

## RB-02 · Escalar instancias (AL-LAT-01, p95 > 400 ms en 1 h)
1. Confirmar que no es síntoma de una caída (la alerta se inhibe si AL-DISP-01 está activa).
2. Subir `WEB_CONCURRENCY` o el plan de la instancia en `render.yaml` (cambio por PR; GitOps lo aplica).
3. Si el plan gratuito estaba suspendido (arranque en frío ~30–50 s), documentarlo: no es degradación del modelo.

## RB-03 · Drift: mitigar y reentrenar (AL-CAL-01, AL-DRF-01, AL-DRF-02)
1. Leer los **términos emergentes** de la alerta (p. ej. `cenzi, codi, dimo, plus`): dicen qué cambió.
2. Verificar que la falla es segura: si el acierto en auditoría sigue ≥ 90 %, el sistema está escalando (no
   respondiendo mal) y no hace falta subir el umbral; si baja, subir `CENZI_UMBRAL` temporalmente.
3. Exportar las consultas escaladas por confianza baja (`escaladas_para_etiquetar.csv`), etiquetarlas y crear un
   lote en `data/lotes/` + `python -m pipeline.validar_datos --actualizar-manifiesto`.
4. Rama `datos/…`, subir `modelo.version`; CI aplica compuertas; al fusionar, Release abre el PR de promoción.
5. Aprobar la promoción (PR y sincronización del Blueprint en Render) y vigilar las alertas 24 h.

## RB-04 · Revisar umbral y catálogo (AL-COB-01, cobertura 6 h < 50 %)
1. Comparar la cobertura por intención en `/metrics` (`cenzi_decisiones_total`) contra la tarjeta del modelo.
2. Si una intención nueva concentra los escalamientos, es drift (RB-03); si es una regla, revisar `app/reglas.py`
   con las sondas de equidad.
