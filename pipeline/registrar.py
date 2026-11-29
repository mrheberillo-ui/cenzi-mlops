"""Etapa 4 del pipeline: versionado y promoción de modelos (registro en Git).

El registro de modelos vive en el repositorio (modelos/registro.json), de modo
que cada alta y cada promoción queda en el historial de Git con autor, fecha y
revisión por pull request. Además se registra en el Model Registry de MLflow.

Subcomandos
-----------
registrar   agrega el candidato aprobado como versión «candidato», genera su
            tarjeta de modelo (modelos/tarjetas/vX.Y.Z.md) y su alias en MLflow.
promover    marca una versión como «campeon», archiva la anterior y actualiza
            la imagen de producción en render.yaml (cambio GitOps).
revertir    vuelve a promover la versión campeona anterior (rollback).

Uso:
    python -m pipeline.registrar registrar [--imagen ghcr.io/...:v1.0.0]
    python -m pipeline.registrar promover 1.1.0
    python -m pipeline.registrar revertir
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime

from pipeline.comun import ARTEFACTOS, RAIZ, REGISTRO, escribir_json, leer_registro

RENDER = RAIZ / "render.yaml"
IMAGEN_BASE = os.getenv("CENZI_IMAGEN", "ghcr.io/mrheberillo-ui/cenzi-mlops-api")


def ahora() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def tarjeta(m: dict, comp: dict) -> str:
    r, p = m["resumen"], m["parametros"]
    estilos = ", ".join(f"{k} {v['ratio']:.2f}" for k, v in m["prueba"]["por_estilo"].items())
    sondas = m.get("sondas_equidad") or {}
    filas = "\n".join(f"| {c['compuerta']} | {c['valor_txt']} | {c['limite_txt']} | {'✅' if c['ok'] else '❌'} |"
                      for c in comp["compuertas"])
    return f"""# Tarjeta de modelo · Cenzi v{m['version_modelo']}

**Descripción:** {m['descripcion']}
**Commit:** `{m['commit']}` · **Entrenado:** {m['entrenado_utc']} · **SHA-256 del artefacto:** `{m['sha256_modelo'][:16]}…`

## Uso previsto
Clasificar consultas escritas de clientes de Financiera Cenzontle (caso académico) en 13 intenciones y
devolver una respuesta pre-aprobada o escalar a una persona. No decide créditos, no accede a datos del
cliente y no debe usarse fuera de este dominio.

## Datos
- Dataset base sintético (`{m['datos']['sha256_base'][:12]}…`), {m['datos']['n_total']} consultas en total.
- Lotes adicionales: {', '.join(m['datos']['lotes']) or 'ninguno'}.
- Partición por frase base: entrenamiento {m['datos']['n_entrenamiento']} · validación {m['datos']['n_validacion']} · prueba {m['datos']['n_prueba']}.

## Modelo
- Algoritmo: {p['algoritmo']} · C = {p['C']} · class_weight = {p['class_weight']}
- Umbral de confianza: {m['umbral_confianza']:.2f} · umbral sensible: {m['umbral_sensible']}
- scikit-learn {m['entorno']['scikit_learn']} · Python {m['entorno']['python']}

## Resultados en prueba (lógica completa de decisión)
| Métrica | Valor |
|---|---:|
| Accuracy del modelo | {r['accuracy_modelo']:.3f} |
| F1 macro | {r['f1_macro_modelo']:.3f} |
| Cobertura | {r['cobertura']:.1%} |
| Acierto en lo respondido | {r['acierto_respondidas']:.1%} |
| Respuestas equivocadas | {r['error_total']:.1%} |
| Quejas/aclaraciones escaladas | {r['quejas_escaladas']:.1%} |
| Latencia p95 (ms) | {r['latencia_p95_ms']:.1f} |

Equidad por estilo (cobertura correcta / global): {estilos}.
Sondas de equidad: {sondas.get('grupos_ratio_ok', '—')}/{sondas.get('n_grupos', '—')} grupos con ratio ≥ 0.80;
falsos escalamientos por regla {sondas.get('falsos_escalamientos_regla', 0):.1%}.

## Compuertas
| Compuerta | Valor | Límite | Resultado |
|---|---:|---:|:---:|
{filas}

## Limitaciones
- Datos sintéticos: las cifras son una referencia del prototipo, no de producción.
- El vocabulario de productos nuevos no visto en entrenamiento baja la confianza (ver monitoreo de drift).
"""


def registrar(imagen: str | None) -> None:
    m = json.loads((ARTEFACTOS / "metricas.json").read_text(encoding="utf-8"))
    comp = json.loads((ARTEFACTOS / "compuertas.json").read_text(encoding="utf-8"))
    if not comp["aprobado"]:
        sys.exit("El candidato no pasó las compuertas: no se registra.")
    reg = leer_registro()
    reg["versiones"] = [v for v in reg["versiones"] if v["version"] != m["version_modelo"]]
    reg["versiones"].append({
        "version": m["version_modelo"], "estado": "candidato", "commit": m["commit"],
        "registrado_utc": ahora(), "sha256_modelo": m["sha256_modelo"],
        "imagen": imagen or f"{IMAGEN_BASE}:v{m['version_modelo']}",
        "umbral": m["umbral_confianza"], "umbral_sensible": m["umbral_sensible"],
        "resumen": m["resumen"],
        "prueba_base": {k: m["prueba_base"][k] for k in ("cobertura", "acierto_respondidas", "error_total",
                                                          "quejas_escaladas", "f1_macro_modelo",
                                                          "ids_respuesta_equivocada")},
        "referencia_confianza": m["referencia_confianza"],
        "mlflow_run_id": _run_id(),
    })
    reg["versiones"].sort(key=lambda v: [int(x) for x in v["version"].split(".")])
    escribir_json(REGISTRO, reg)
    ruta = RAIZ / "modelos" / "tarjetas" / f"v{m['version_modelo']}.md"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(tarjeta(m, comp), encoding="utf-8")
    _alias_mlflow(m["version_modelo"], "candidato")
    print(f"v{m['version_modelo']} registrada como candidato · tarjeta {ruta.relative_to(RAIZ)}")


def promover(version: str, motivo: str = "promocion") -> None:
    reg = leer_registro()
    v = next((x for x in reg["versiones"] if x["version"] == version), None)
    if v is None:
        sys.exit(f"La versión {version} no está en el registro")
    anterior = reg.get("campeon")
    for x in reg["versiones"]:
        if x["version"] == anterior and anterior != version:
            x["estado"] = "archivado"
    v["estado"] = "campeon"
    v["promovido_utc"] = ahora()
    reg["campeon"] = version
    reg.setdefault("historial", []).append({"utc": ahora(), "accion": motivo, "de": anterior, "a": version})
    escribir_json(REGISTRO, reg)
    texto = RENDER.read_text(encoding="utf-8")
    nuevo, n = re.subn(r"(url:\s*)\S*cenzi-mlops-api:\S+", rf"\g<1>{v['imagen']}", texto)
    if n != 1:
        sys.exit("No se encontró la imagen de la API en render.yaml")
    RENDER.write_text(nuevo, encoding="utf-8")
    _alias_mlflow(version, "campeon")
    print(f"Campeón: v{anterior} -> v{version} · render.yaml apunta a {v['imagen']}")


def revertir() -> None:
    reg = leer_registro()
    previo = next((h["de"] for h in reversed(reg.get("historial", [])) if h["a"] == reg["campeon"] and h["de"]), None)
    if not previo:
        sys.exit("No hay versión anterior a la cual regresar")
    promover(previo, motivo="rollback")


def _run_id() -> str | None:
    p = ARTEFACTOS / "mlflow_run.json"
    return json.loads(p.read_text())["run_id"] if p.exists() else None


def _alias_mlflow(version: str, alias: str) -> None:
    """Registra el modelo en el Model Registry de MLflow y le asigna un alias (si hay corrida local)."""
    if os.getenv("CENZI_MLFLOW", "1") == "0":
        return
    try:
        import mlflow
        from mlflow import MlflowClient
    except ImportError:
        return
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{RAIZ / 'mlflow.db'}"))
    cliente = MlflowClient()
    nombre = "cenzi-clasificador"
    try:
        existentes = cliente.search_model_versions(f"name='{nombre}' and tag.version_cenzi='{version}'")
        if existentes:
            mv = existentes[0]
        else:
            run_id = _run_id()
            if not run_id:
                return
            mv = mlflow.register_model(f"runs:/{run_id}/modelo", nombre, tags={"version_cenzi": version})
        cliente.set_registered_model_alias(nombre, alias, mv.version)
        print(f"MLflow: {nombre} versión {mv.version} -> alias «{alias}»")
    except Exception as e:  # el registro en Git es la fuente de verdad; MLflow es complementario
        print(f"MLflow: no se pudo asignar el alias ({e})", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("registrar")
    r.add_argument("--imagen")
    p = sub.add_parser("promover")
    p.add_argument("version")
    sub.add_parser("revertir")
    a = ap.parse_args()
    if a.cmd == "registrar":
        registrar(a.imagen)
    elif a.cmd == "promover":
        promover(a.version)
    else:
        revertir()


if __name__ == "__main__":
    main()
