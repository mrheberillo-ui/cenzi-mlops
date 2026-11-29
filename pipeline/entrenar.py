"""Etapa 2 del pipeline: entrenamiento, selección de umbrales y evaluación.

1. Une el dataset base con los lotes etiquetados declarados en params.yaml.
2. Parte por frase base: el dataset base con GroupShuffleSplit de semilla fija
   (prueba 20 %, validación 20 %, entrenamiento 60 %) y los lotes nuevos con un
   hash estable. La partición del dataset base no cambia entre versiones, así
   que las métricas de dos versiones del modelo son comparables.
3. Entrena con entrenamiento, elige en validación la política de escalamiento
   sensible (opcional) y el umbral de confianza.
4. Reentrena con entrenamiento + validación (modelo que se despliega) y lo
   evalúa en prueba con la MISMA lógica de decisión que usa la API.
5. Escribe artefactos/ (modelo, métricas, conjunto de prueba) y, si MLflow está
   disponible, registra la corrida (parámetros, métricas, artefactos y modelo).

Uso:  python -m pipeline.entrenar [--sin-mlflow]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import sys
import time
from datetime import UTC, datetime

import joblib
import numpy as np
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from app.modelo import ClasificadorCenzi
from pipeline.comun import ARTEFACTOS, RAIZ, commit_actual, escribir_json, leer_csv, leer_params, sha256


# ---------------------------------------------------------------------------
def particion_hash(frase_base: str, p_prueba: float, p_val: float) -> str:
    """Asigna un grupo nuevo (de un lote) a prueba/validación/entrenamiento con un hash estable."""
    u = int(hashlib.md5(frase_base.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    if u < p_prueba:
        return "prueba"
    if u < p_prueba + (1 - p_prueba) * p_val:
        return "validacion"
    return "entrenamiento"


def particion_base(filas: list[dict], p_prueba: float, p_val: float, semilla: int) -> None:
    """Partición del dataset base por frase base (GroupShuffleSplit, semilla fija).

    Es la misma partición que usaron el despliegue y la monitorización anteriores,
    de modo que las cifras de la v1.0.0 se pueden conciliar con ellas. Como el
    dataset base no cambia, la partición es idéntica en todas las versiones.
    """
    g = np.array([f["frase_base"] for f in filas])
    idx = np.arange(len(filas))
    idx_tv, idx_te = next(GroupShuffleSplit(n_splits=1, test_size=p_prueba, random_state=semilla).split(idx, groups=g))
    sub_tr, sub_va = next(GroupShuffleSplit(n_splits=1, test_size=p_val, random_state=semilla)
                          .split(idx_tv, groups=g[idx_tv]))
    for i in idx_te:
        filas[i]["conjunto"] = "prueba"
    for i in idx_tv[sub_va]:
        filas[i]["conjunto"] = "validacion"
    for i in idx_tv[sub_tr]:
        filas[i]["conjunto"] = "entrenamiento"


def construir_pipeline(pm: dict) -> Pipeline:
    caracteristicas = FeatureUnion([
        ("palabras", TfidfVectorizer(analyzer="word", ngram_range=tuple(pm["ngramas_palabras"]),
                                     strip_accents="unicode", lowercase=True, sublinear_tf=True)),
        ("caracteres", TfidfVectorizer(analyzer="char_wb", ngram_range=tuple(pm["ngramas_caracteres"]),
                                       strip_accents="unicode", lowercase=True, sublinear_tf=True,
                                       min_df=pm["min_df_caracteres"])),
    ])
    if pm["algoritmo"] == "regresion_logistica":
        clf = LogisticRegression(C=pm["C"], class_weight=pm["class_weight"], max_iter=3000,
                                 random_state=pm["semilla"])
    elif pm["algoritmo"] == "svm_lineal_calibrado":
        clf = CalibratedClassifierCV(LinearSVC(C=pm["C"], class_weight=pm["class_weight"],
                                               random_state=pm["semilla"]), cv=3, method="sigmoid")
    else:
        raise ValueError(f"algoritmo desconocido: {pm['algoritmo']}")
    return Pipeline([("tfidf", caracteristicas), ("clf", clf)])


def artefacto(pipe, umbral, umbral_sensible, respuestas, version, metricas=None) -> dict:
    return {"pipeline": pipe, "umbral": umbral, "umbral_sensible": umbral_sensible,
            "respuestas": respuestas, "version": version, "metricas_prueba": metricas or {}}


# ---------------------------------------------------------------------------
def metricas_sistema(clf: ClasificadorCenzi, filas: list[dict]) -> dict:
    """Métricas de negocio con la lógica de decisión completa (modelo + reglas + umbrales)."""
    textos = [f["texto"] for f in filas]
    y = np.array([f["intencion"] for f in filas])
    dec = clf.decidir_lote(textos)
    pred = np.array([d[0] for d in dec])
    responde = np.array([d[2] == "responder" for d in dec])
    correcto = pred == y
    sensibles = np.array([f["accion"] == "escalar" for f in filas])
    cobertura = float(responde.mean())
    acierto = float(correcto[responde].mean()) if responde.any() else 0.0

    por_estilo = {}
    for estilo in sorted({f.get("estilo", "original") for f in filas}):
        m = np.array([f.get("estilo", "original") == estilo for f in filas]) & ~sensibles
        if m.sum() >= 10:
            cob_ok = float((responde & correcto)[m].mean())
            por_estilo[estilo] = {"n": int(m.sum()), "cobertura_correcta": round(cob_ok, 4)}
    global_ok = float((responde & correcto)[~sensibles].mean()) if (~sensibles).any() else 0.0
    for v in por_estilo.values():
        v["ratio"] = round(v["cobertura_correcta"] / global_ok, 4) if global_ok else 0.0

    motivos: dict[str, int] = {}
    for d in dec:
        motivos[d[3]] = motivos.get(d[3], 0) + 1
    return {
        "n": len(filas),
        "accuracy_modelo": float(correcto.mean()),
        "f1_macro_modelo": float(f1_score(y, pred, average="macro")),
        "cobertura": cobertura,
        "acierto_respondidas": acierto,
        "error_total": float((responde & ~correcto).mean()),
        "quejas_escaladas": float((~responde)[sensibles].mean()) if sensibles.any() else 1.0,
        "cobertura_correcta_global": global_ok,
        "equidad_ratio_min": min((v["ratio"] for v in por_estilo.values()), default=1.0),
        "por_estilo": por_estilo,
        "motivos": motivos,
        "ids_respuesta_equivocada": [f["id"] for f, r, c in zip(filas, responde, correcto, strict=True) if r and not c],
    }


def metricas_sondas(clf: ClasificadorCenzi, filas: list[dict], cobertura_global: float) -> dict:
    """Sondas de equidad: consultas benignas escritas en estilos poco representados."""
    grupos: dict[str, dict] = {}
    dec = clf.decidir_lote([f["texto"] for f in filas])
    for f, d in zip(filas, dec, strict=True):
        g = grupos.setdefault(f["grupo"], {"n": 0, "correctas": 0, "por_regla": 0})
        g["n"] += 1
        g["correctas"] += int(d[2] == "responder" and d[0] == f["intencion"])
        g["por_regla"] += int(d[3] == "regla_queja_aclaracion")
    for g in grupos.values():
        g["cobertura_correcta"] = round(g["correctas"] / g["n"], 4)
        g["ratio"] = round(g["cobertura_correcta"] / cobertura_global, 4) if cobertura_global else 0.0
    total = sum(g["n"] for g in grupos.values())
    return {"grupos": grupos,
            "grupos_ratio_ok": sum(g["ratio"] >= 0.8 for g in grupos.values()),
            "n_grupos": len(grupos),
            "falsos_escalamientos_regla": round(sum(g["por_regla"] for g in grupos.values()) / total, 4)}


CUBETAS_CONF = (0.2, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)   # las mismas que expone /metrics


def distribucion_confianza(clf: ClasificadorCenzi, textos: list[str]) -> list[float]:
    """Proporción de consultas por cubeta de confianza: referencia para medir drift (PSI) en producción."""
    conf = clf.pipeline.predict_proba(textos).max(axis=1)
    bordes = (0.0, *CUBETAS_CONF)
    return [round(float(((conf > lo) & (conf <= hi)).mean()), 4) for lo, hi in zip(bordes[:-1], bordes[1:], strict=True)]


def latencia(clf: ClasificadorCenzi, textos: list[str], repeticiones: int = 300) -> dict:
    tiempos = []
    for i in range(repeticiones):
        t0 = time.perf_counter()
        clf.clasificar(textos[i % len(textos)])
        tiempos.append((time.perf_counter() - t0) * 1000)
    return {"p50_ms": float(np.percentile(tiempos, 50)), "p95_ms": float(np.percentile(tiempos, 95))}


# ---------------------------------------------------------------------------
def elegir_umbral_sensible(pm, filas_tv, presupuesto: float) -> float:
    """Umbral de la política sensible con probabilidades fuera de muestra (GroupKFold, 5 particiones).

    Se elige el umbral más bajo de P(queja) + P(aclaración) cuyo costo —consultas NO sensibles que el
    modelo mandaría a una persona— no rebase el presupuesto. No se usa validación porque el léxico de
    las reglas se ajustó con ese conjunto y la mediría con optimismo.
    """
    from sklearn.model_selection import GroupKFold
    X = np.array([f["texto"] for f in filas_tv])
    y = np.array([f["intencion"] for f in filas_tv])
    g = np.array([f["frase_base"] for f in filas_tv])
    oof, clases = np.zeros((len(X), len(set(y)))), None
    for tr, va in GroupKFold(n_splits=5).split(X, y, g):
        p = construir_pipeline(pm).fit(X[tr], y[tr])
        oof[va], clases = p.predict_proba(X[va]), list(p.classes_)
    p_sens = oof[:, [clases.index(c) for c in ("queja", "aclaracion")]].sum(axis=1)
    no_sens = ~np.isin(y, ["queja", "aclaracion"])
    for u in np.round(np.arange(0.05, 0.96, 0.05), 2):
        if (p_sens[no_sens] >= u).mean() <= presupuesto:
            return float(u)
    return 0.95


def elegir_umbral(pipe, respuestas, filas_val, u_sens, meta) -> tuple[float, list[dict]]:
    curva, elegido = [], None
    for u in np.round(np.arange(0.10, 0.96, 0.01), 2):
        clf = ClasificadorCenzi(artefacto=artefacto(pipe, float(u), u_sens, respuestas, "tmp"))
        m = metricas_sistema(clf, filas_val)
        curva.append({"umbral": float(u), "cobertura": m["cobertura"], "acierto": m["acierto_respondidas"],
                      "error_total": m["error_total"]})
        if elegido is None and m["acierto_respondidas"] >= meta:
            elegido = float(u)
    return (elegido if elegido is not None else 0.95), curva


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-mlflow", action="store_true")
    args = ap.parse_args()

    P = leer_params()
    pm, pd_, pdec = P["modelo"], P["datos"], P["decision"]
    np.random.seed(pm["semilla"])
    respuestas = {r["intencion"]: r for r in leer_csv(RAIZ / pd_["respuestas"])}

    filas = [dict(f, origen="base") for f in leer_csv(RAIZ / pd_["base"])]
    particion_base(filas, pd_["prueba"], pd_["validacion"], pm["semilla"])
    for lote in pd_.get("lotes") or []:
        nuevas = [dict(f, origen=lote) for f in leer_csv(RAIZ / lote)]
        for f in nuevas:
            f["conjunto"] = particion_hash(f["frase_base"], pd_["prueba"], pd_["validacion"])
        filas += nuevas
    tr = [f for f in filas if f["conjunto"] == "entrenamiento"]
    va = [f for f in filas if f["conjunto"] == "validacion"]
    te = [f for f in filas if f["conjunto"] == "prueba"]
    te_base = [f for f in te if f["origen"] == "base"]
    grupos = {c: {f["frase_base"] for f in filas if f["conjunto"] == c} for c in ("entrenamiento", "validacion", "prueba")}
    assert not (grupos["entrenamiento"] & grupos["prueba"]) and not (grupos["validacion"] & grupos["prueba"])

    # 1) modelo con entrenamiento -> umbrales en validación
    pipe_tr = construir_pipeline(pm).fit([f["texto"] for f in tr], [f["intencion"] for f in tr])
    u_sens = (elegir_umbral_sensible(pm, tr + va, pdec["presupuesto_escalamiento_extra"])
              if pdec["politica_sensible"] else None)
    umbral, curva = elegir_umbral(pipe_tr, respuestas, va, u_sens, pdec["meta_acierto_validacion"])

    # 2) modelo final con entrenamiento + validación -> evaluación en prueba
    tv = tr + va
    t0 = time.perf_counter()
    pipe = construir_pipeline(pm).fit([f["texto"] for f in tv], [f["intencion"] for f in tv])
    seg_entrenamiento = time.perf_counter() - t0
    clf = ClasificadorCenzi(artefacto=artefacto(pipe, umbral, u_sens, respuestas, pm["version"]))
    m_te = metricas_sistema(clf, te)
    m_base = metricas_sistema(clf, te_base)
    sondas = metricas_sondas(clf, leer_csv(RAIZ / pd_["sondas_equidad"]), m_te["cobertura_correcta_global"]) \
        if (RAIZ / pd_["sondas_equidad"]).exists() else None
    lat = latencia(clf, [f["texto"] for f in te])
    y_te = [f["intencion"] for f in te]
    pred_te = pipe.predict([f["texto"] for f in te])

    resumen = {k: m_te[k] for k in ("accuracy_modelo", "f1_macro_modelo", "cobertura", "acierto_respondidas",
                                    "error_total", "quejas_escaladas", "equidad_ratio_min")}
    resumen["latencia_p95_ms"] = lat["p95_ms"]

    ARTEFACTOS.mkdir(exist_ok=True)
    ruta_modelo = ARTEFACTOS / "cenzi_model.joblib"
    joblib.dump(artefacto(pipe, umbral, u_sens, respuestas, pm["version"], resumen), ruta_modelo)
    metricas = {
        "version_modelo": pm["version"],
        "descripcion": pm["descripcion"],
        "commit": commit_actual(),
        "entrenado_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "entorno": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
                    "sistema": platform.platform(terse=True)},
        "parametros": pm,
        "datos": {"sha256_base": sha256(RAIZ / pd_["base"]),
                  "lotes": {lote: sha256(RAIZ / lote) for lote in pd_.get("lotes") or []},
                  "n_total": len(filas), "n_entrenamiento": len(tr), "n_validacion": len(va), "n_prueba": len(te),
                  "n_prueba_base": len(te_base)},
        "umbral_confianza": umbral,
        "umbral_sensible": u_sens,
        "segundos_entrenamiento": round(seg_entrenamiento, 2),
        "sha256_modelo": sha256(ruta_modelo),
        "tamano_modelo_kb": round(ruta_modelo.stat().st_size / 1024, 1),
        "prueba": m_te,
        "prueba_base": m_base,
        "sondas_equidad": sondas,
        "latencia": lat,
        "referencia_confianza": {"cubetas": list(CUBETAS_CONF),
                                 "proporciones": distribucion_confianza(clf, [f["texto"] for f in te])},
        "resumen": resumen,
        "clases": pipe.classes_.tolist(),
        "matriz_confusion": confusion_matrix(y_te, pred_te, labels=pipe.classes_).tolist(),
        "accuracy_check": float(accuracy_score(y_te, pred_te)),
        "curva_umbral_validacion": curva,
    }
    escribir_json(ARTEFACTOS / "metricas.json", metricas)
    with (ARTEFACTOS / "conjunto_prueba.csv").open("w", encoding="utf-8", newline="") as f:
        import csv
        w = csv.DictWriter(f, fieldnames=["id", "texto", "intencion", "accion", "frase_base", "estilo", "origen"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(te)

    print(f"Cenzi v{pm['version']} · datos {len(filas)} (train {len(tr)} · val {len(va)} · test {len(te)})")
    print(f"Umbral de confianza {umbral:.2f} · umbral sensible {u_sens}")
    print("Prueba -> " + " | ".join(f"{k} {v:.3f}" for k, v in resumen.items()))
    if sondas:
        print(f"Sondas de equidad: {sondas['grupos_ratio_ok']}/{sondas['n_grupos']} grupos con ratio >= 0.80 · "
              f"falsos escalamientos por regla {sondas['falsos_escalamientos_regla']:.1%}")

    if not args.sin_mlflow and os.getenv("CENZI_MLFLOW", "1") != "0":
        registrar_mlflow(P, metricas, pipe, ruta_modelo)


def registrar_mlflow(P: dict, metricas: dict, pipe, ruta_modelo) -> None:
    try:
        import mlflow
        import mlflow.sklearn
    except ImportError:
        print("MLflow no instalado: se omite el registro de la corrida", file=sys.stderr)
        return
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{RAIZ / 'mlflow.db'}"))
    mlflow.set_experiment("cenzi-mlops")
    pm = P["modelo"]
    with mlflow.start_run(run_name=f"v{pm['version']}-{metricas['commit']}") as run:
        mlflow.set_tags({"version_modelo": pm["version"], "commit": metricas["commit"],
                         "algoritmo": pm["algoritmo"], "origen": os.getenv("CENZI_ORIGEN", "local")})
        mlflow.log_params({f"modelo.{k}": v for k, v in pm.items() if k != "descripcion"})
        mlflow.log_params({"decision.umbral": metricas["umbral_confianza"],
                           "decision.umbral_sensible": metricas["umbral_sensible"],
                           "datos.sha256_base": metricas["datos"]["sha256_base"][:16],
                           "datos.lotes": ",".join(metricas["datos"]["lotes"]) or "ninguno",
                           "datos.n_total": metricas["datos"]["n_total"]})
        mlflow.log_metrics({k: float(v) for k, v in metricas["resumen"].items()})
        if metricas["sondas_equidad"]:
            mlflow.log_metric("falsos_escalamientos_regla", metricas["sondas_equidad"]["falsos_escalamientos_regla"])
        for estilo, v in metricas["prueba"]["por_estilo"].items():
            mlflow.log_metric(f"equidad.{estilo}", v["ratio"])
        for punto in metricas["curva_umbral_validacion"]:
            paso = int(round(punto["umbral"] * 100))
            mlflow.log_metric("val.cobertura", punto["cobertura"], step=paso)
            mlflow.log_metric("val.acierto", punto["acierto"], step=paso)
        mlflow.log_artifact(str(ARTEFACTOS / "metricas.json"))
        mlflow.log_artifact(str(RAIZ / "params.yaml"))
        mlflow.sklearn.log_model(pipe, name="modelo", input_example=["cuándo es mi fecha de pago"],
                                 skops_trusted_types=["sklearn.calibration._CalibratedClassifier",
                                                      "sklearn.calibration._SigmoidCalibration"])
        escribir_json(ARTEFACTOS / "mlflow_run.json", {"run_id": run.info.run_id,
                                                       "experiment_id": run.info.experiment_id})
    print(f"MLflow: corrida {run.info.run_id} registrada en el experimento cenzi-mlops")


if __name__ == "__main__":
    main()
