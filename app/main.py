"""API REST de Cenzi: clasificación de consultas de clientes.

Endpoints
---------
GET  /health                 liveness (el proceso responde)
GET  /ready                  readiness (el modelo está cargado)
GET  /v1/info                versión, umbral, intenciones y métricas de prueba
GET  /v1/intenciones         catálogo de intenciones y su acción
POST /v1/clasificar          clasifica una consulta
POST /v1/clasificar/lote     clasifica hasta CENZI_MAX_LOTE consultas
GET  /v1/metricas            contadores de uso desde el arranque
GET  /metrics                métricas en formato Prometheus (monitoreo)
GET  /version                versión del modelo, SHA-256 del artefacto y commit
GET  /docs                   documentación OpenAPI (Swagger UI)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import reglas
from .config import config
from .esquemas import Clasificacion, ClasificacionLote, Consulta, ConsultaLote, Salud
from .modelo import ClasificadorCenzi

logging.basicConfig(level=config.nivel_log, format="%(message)s")
log = logging.getLogger("cenzi")

ESTADO: dict = {"modelo": None, "inicio": time.time(), "error_carga": None}
CONTADORES: Counter = Counter()
CANDADO = Lock()
COMMIT = os.getenv("CENZI_COMMIT", "local")
CUBETAS_MS = (5, 10, 25, 50, 100, 250, 500, 1000)
CUBETAS_CONF = (0.2, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
HIST_MS: Counter = Counter()
HIST_CONF: Counter = Counter()
POR_INTENCION: Counter = Counter()


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    try:
        ESTADO["modelo"] = ClasificadorCenzi(config.ruta_modelo, config.umbral)
        log.info(json.dumps({"evento": "modelo_cargado", "ruta": str(config.ruta_modelo),
                             "version": ESTADO["modelo"].version, "umbral": ESTADO["modelo"].umbral}))
    except Exception as e:  # el contenedor arranca, pero /ready responde 503
        ESTADO["error_carga"] = str(e)
        log.error(json.dumps({"evento": "error_carga_modelo", "detalle": str(e)}))
    yield


app = FastAPI(
    title="Cenzi API",
    version=os.getenv("CENZI_VERSION", "1.x"),
    description="Clasificador de consultas de clientes de Financiera Cenzontle (caso académico, datos sintéticos).",
    lifespan=ciclo_de_vida,
)
app.add_middleware(CORSMiddleware, allow_origins=config.origenes_cors, allow_methods=["GET", "POST"],
                   allow_headers=["*"])


@app.middleware("http")
async def bitacora(request: Request, call_next):
    id_solicitud = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    request.state.id_solicitud = id_solicitud
    t0 = time.perf_counter()
    respuesta = await call_next(request)
    ms = round((time.perf_counter() - t0) * 1000, 2)
    respuesta.headers["x-request-id"] = id_solicitud
    respuesta.headers["x-process-time-ms"] = str(ms)
    with CANDADO:
        CONTADORES[f"http_{respuesta.status_code}"] += 1
    if request.url.path.startswith("/v1/clasificar"):
        with CANDADO:
            HIST_MS["n"] += 1
            HIST_MS["suma"] += ms
            for c in CUBETAS_MS:
                if ms <= c:
                    HIST_MS[c] += 1
    log.info(json.dumps({"evento": "http", "id": id_solicitud, "metodo": request.method,
                         "ruta": request.url.path, "estado": respuesta.status_code, "ms": ms}))
    return respuesta


TRADUCCIONES = {
    "missing": "campo obligatorio",
    "string_type": "debe ser texto",
    "list_type": "debe ser una lista",
    "extra_forbidden": "campo no permitido",
    "literal_error": "valor no permitido",
    "json_invalid": "JSON mal formado",
    "too_short": "la lista no puede estar vacía",
}


def _traducir(e: dict) -> str:
    if e.get("type") == "value_error":
        return str(e.get("msg", "")).replace("Value error, ", "")
    return TRADUCCIONES.get(e.get("type"), str(e.get("msg", "")))


@app.exception_handler(RequestValidationError)
async def error_validacion(request: Request, exc: RequestValidationError):
    errores = [{"campo": "cuerpo" if e.get("type") == "json_invalid"
                else ".".join(str(p) for p in e.get("loc", [])[1:]) or "cuerpo",
                "mensaje": _traducir(e)} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": "solicitud_invalida", "detalles": errores,
                                                  "id_solicitud": getattr(request.state, "id_solicitud", None)})


def _modelo() -> ClasificadorCenzi:
    if ESTADO["modelo"] is None:
        raise HTTPException(status_code=503, detail="modelo no disponible")
    return ESTADO["modelo"]


def _clasificar(texto: str, id_solicitud: str, canal: str = "web") -> Clasificacion:
    m = _modelo()
    r = m.clasificar(texto)
    with CANDADO:
        CONTADORES["consultas"] += 1
        CONTADORES[f"accion_{r.accion}"] += 1
        CONTADORES[f"motivo_{r.motivo}"] += 1
        POR_INTENCION[(r.intencion, r.accion)] += 1
        HIST_CONF["n"] += 1
        for c in CUBETAS_CONF:
            if r.confianza <= c:
                HIST_CONF[c] += 1
    # Registro de auditoría: cada decisión queda trazable a la versión exacta del modelo.
    # El texto se guarda enmascarado y con su huella SHA-256 (no se guardan datos sensibles).
    log.info(json.dumps({"evento": "clasificacion", "id": id_solicitud, "canal": canal,
                         "texto": reglas.enmascarar(texto)[:120],
                         "huella_texto": hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16],
                         "intencion": r.intencion, "confianza": r.confianza, "accion": r.accion,
                         "motivo": r.motivo, "version_modelo": m.version, "sha256_modelo": m.sha256[:12],
                         "commit": COMMIT, "umbral": m.umbral, "latencia_ms": r.latencia_ms}, ensure_ascii=False))
    return Clasificacion(id_solicitud=id_solicitud, umbral=m.umbral, version_modelo=m.version, **r.__dict__)


@app.get("/health", response_model=Salud, tags=["operación"])
def health():
    m = ESTADO["modelo"]
    return Salud(estado="ok", modelo_cargado=m is not None, version_modelo=m.version if m else None,
                 entorno=config.entorno, tiempo_activo_s=round(time.time() - ESTADO["inicio"], 1))


@app.get("/ready", tags=["operación"])
def ready():
    if ESTADO["modelo"] is None:
        return JSONResponse(status_code=503, content={"estado": "no_listo", "detalle": ESTADO["error_carga"]})
    return {"estado": "listo"}


@app.get("/v1/info", tags=["modelo"])
def info():
    m = _modelo()
    return {"version_modelo": m.version, "umbral": m.umbral, "umbral_sensible": m.umbral_sensible,
            "sha256_modelo": m.sha256, "commit": COMMIT, "intenciones": m.clases,
            "max_caracteres": config.max_caracteres, "max_lote": config.max_lote,
            "metricas_prueba": m.metricas}


@app.get("/v1/intenciones", tags=["modelo"])
def intenciones():
    m = _modelo()
    return [{"intencion": k, "accion": v["accion"]} for k, v in sorted(m.respuestas.items())]


@app.post("/v1/clasificar", response_model=Clasificacion, tags=["modelo"])
def clasificar(consulta: Consulta, request: Request):
    return _clasificar(consulta.texto, request.state.id_solicitud, consulta.canal)


@app.post("/v1/clasificar/lote", response_model=ClasificacionLote, tags=["modelo"])
def clasificar_lote(lote: ConsultaLote, request: Request):
    base = request.state.id_solicitud
    resultados = [_clasificar(t, f"{base}-{i}") for i, t in enumerate(lote.textos)]
    return ClasificacionLote(total=len(resultados), resultados=resultados)


@app.get("/v1/metricas", tags=["operación"])
def metricas():
    with CANDADO:
        return {"tiempo_activo_s": round(time.time() - ESTADO["inicio"], 1), **dict(CONTADORES)}


@app.get("/version", tags=["operación"])
def version():
    m = ESTADO["modelo"]
    return {"version_modelo": m.version if m else None, "sha256_modelo": m.sha256 if m else None,
            "commit": COMMIT, "entorno": config.entorno}


@app.get("/metrics", tags=["operación"])
def metrics_prometheus():
    """Exposición en formato de texto de Prometheus (contadores e histogramas)."""
    from fastapi.responses import PlainTextResponse
    m = ESTADO["modelo"]
    v = m.version if m else "ninguna"
    out = ["# HELP cenzi_modelo_info Versión del modelo en servicio",
           "# TYPE cenzi_modelo_info gauge",
           f'cenzi_modelo_info{{version="{v}",commit="{COMMIT}"}} 1',
           "# TYPE cenzi_tiempo_activo_segundos gauge",
           f"cenzi_tiempo_activo_segundos {time.time() - ESTADO['inicio']:.1f}",
           "# TYPE cenzi_http_respuestas_total counter"]
    with CANDADO:
        for k, n in sorted(CONTADORES.items()):
            if k.startswith("http_"):
                out.append(f'cenzi_http_respuestas_total{{codigo="{k[5:]}"}} {n}')
        out.append("# TYPE cenzi_decisiones_total counter")
        for (intencion, accion), n in sorted(POR_INTENCION.items()):
            out.append(f'cenzi_decisiones_total{{intencion="{intencion}",accion="{accion}"}} {n}')
        out.append("# TYPE cenzi_motivos_total counter")
        for k, n in sorted(CONTADORES.items()):
            if k.startswith("motivo_"):
                out.append(f'cenzi_motivos_total{{motivo="{k[7:]}"}} {n}')
        out.append("# TYPE cenzi_latencia_ms histogram")
        for c in CUBETAS_MS:
            out.append(f'cenzi_latencia_ms_bucket{{le="{c}"}} {HIST_MS[c]}')
        out += [f'cenzi_latencia_ms_bucket{{le="+Inf"}} {HIST_MS["n"]}',
                f"cenzi_latencia_ms_sum {HIST_MS['suma']:.2f}", f"cenzi_latencia_ms_count {HIST_MS['n']}"]
        out.append("# TYPE cenzi_confianza histogram")
        for c in CUBETAS_CONF:
            out.append(f'cenzi_confianza_bucket{{le="{c}"}} {HIST_CONF[c]}')
        out += [f'cenzi_confianza_bucket{{le="+Inf"}} {HIST_CONF["n"]}', f"cenzi_confianza_count {HIST_CONF['n']}"]
    return PlainTextResponse("\n".join(out) + "\n", media_type="text/plain; version=0.0.4")
