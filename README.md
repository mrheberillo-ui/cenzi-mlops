# Cenzi · Pipeline MLOps/GitOps

Pipeline automatizado de punta a punta para **Cenzi**, el clasificador de consultas de clientes de
Financiera Cenzontle (caso académico, datos sintéticos). Cenzi reconoce la intención de una consulta
escrita (13 intenciones) y devuelve una respuesta pre-aprobada o escala a una persona.

Proyecto final de **MSCA2102** (Maestría en Ciencia de Datos e IA, Tecmilenio).

```
 PR ──► CI ──────────────────────────────► merge ──► Release ─────────────► PR de promoción ──► merge ──► GitOps ─────────────► Render
        código · datos · modelo ·                     reentrena · GHCR ·      registro.json +              staging (imagen exacta)
        compuertas · contenedor · seguridad           GitHub Release          render.yaml                  producción · rollback
                                                                                                          ▲
                                         Monitoreo diario (sonda) ── alertas ── issue ── lote etiquetado ─┘ (reentrenamiento)
```

## Qué hace cada pieza

| Etapa | Archivo | Qué garantiza |
|---|---|---|
| Contrato de datos | `pipeline/validar_datos.py` | 11 reglas (esquema, catálogo, contradicciones, fuga entre conjuntos, balance, datos personales, integridad SHA-256 contra `data/manifiesto.json`) |
| Entrenamiento | `pipeline/entrenar.py` | Partición por frase base, umbrales elegidos sin tocar prueba, evaluación con la misma lógica que la API, registro en MLflow |
| Compuertas de calidad | `pipeline/compuertas.py` + `params.yaml` | Metas de negocio, equidad, latencia y **no inferioridad** contra el campeón (McNemar, cobertura y F1) |
| Versionado de modelos | `pipeline/registrar.py`, `modelos/registro.json`, `modelos/tarjetas/` | Registro en Git (con revisión por PR) + Model Registry de MLflow con alias `candidato`/`campeon` + GitHub Releases |
| CI | `.github/workflows/ci.yml` | Lint, pruebas unitarias, de datos, de API y de comportamiento, construcción de la imagen, prueba de humo, `pip-audit` |
| Release (CD) | `.github/workflows/release.yml` | Imagen inmutable en GHCR (`:vX.Y.Z`, `:sha-…`), Release con artefactos, PR de promoción |
| GitOps | `render.yaml` + `.github/workflows/gitops-deploy.yml` | Estado deseado en Git; staging efímero con la imagen exacta; verificación en producción; rollback automático |
| Monitoreo | `app/main.py` (`/metrics`), `monitoreo/` | Métricas Prometheus, bitácora de auditoría por decisión, sonda diaria, 6 reglas de alerta con persistencia, enfriamiento e inhibición |
| Operación | `operacion/`, `docs/RUNBOOKS.md`, `docs/operacion/` | Simulación de una semana de producción con incidentes inyectados, runbooks y resultados |

## Uso local

```bash
pip install -r requirements-dev.txt
python -m pipeline.validar_datos        # contrato de datos
python -m pipeline.entrenar             # entrena, evalúa y registra en MLflow (mlflow.db)
python -m pipeline.compuertas           # compuertas de calidad
pytest -q                               # pruebas de código, datos, API y comportamiento
uvicorn app.main:app --port 8000        # API en http://localhost:8000/docs
mlflow ui --backend-store-uri sqlite:///mlflow.db
```

## Cómo se publica una versión nueva del modelo

1. Rama nueva → cambia código, datos (`data/lotes/…` + `python -m pipeline.validar_datos --actualizar-manifiesto`)
   o hiperparámetros, y sube `modelo.version` en `params.yaml`.
2. Abre un PR. CI entrena el candidato y publica la tabla de compuertas en la corrida.
3. Al fusionar, **Release del modelo** publica la imagen y el Release, y abre el PR «Promover modelo vX.Y.Z».
4. Al aprobar y fusionar la promoción, **GitOps · Despliegue** prueba la imagen en staging y la lleva a producción.
5. Para regresar a la versión anterior: `python -m pipeline.registrar revertir` en un PR (o el rollback automático).

## Configuración única en GitHub y Render

- Settings → Actions → General → *Workflow permissions*: **Read and write** y **Allow GitHub Actions to create and approve pull requests**.
- Settings → Branches: proteger `main` exigiendo los checks de CI.
- Paquetes `cenzi-mlops-api` y `cenzi-mlops-web` en GHCR con visibilidad **pública** (para que Render los descargue).
- Render → New → Blueprint → este repositorio. Variable del repositorio `PROD_URL` = URL pública de la API.
- Con el Blueprint creado desde la URL pública del repositorio, Render muestra cada cambio de `render.yaml` como
  una sincronización que se **aprueba** (Blueprint → Manual sync → Approve): es la segunda aprobación humana de la
  promoción. El workflow espera hasta 20 min a que `/version` reporte la versión declarada; si no, revierte.
- Opcional: secreto `RENDER_DEPLOY_HOOK_API` para desplegar la imagen sin esa aprobación manual.

## Despliegue actual

- API: https://cenzi-mlops-api.onrender.com (`/docs`, `/version`, `/metrics`) · Web: https://cenzi-mlops-web.onrender.com
- Plan gratuito de Render: el servicio se suspende sin tráfico y tarda ~30–50 s en despertar.

## Estructura

```
app/            API FastAPI (modelo, reglas, métricas, bitácora de auditoría)
pipeline/       validar_datos · entrenar · compuertas · registrar
data/           dataset base, lotes etiquetados, sondas de equidad, manifiesto
modelos/        registro de modelos (fuente de verdad) y tarjetas de modelo
monitoreo/      sonda, reglas de alerta, conjunto dorado
operacion/      simulación de operación y resultados
pruebas/        prueba de humo contra un despliegue
tests/          pytest
docker/         Dockerfile de la API
frontend/       interfaz web
docs/           bitácora del proyecto y evidencias
```
