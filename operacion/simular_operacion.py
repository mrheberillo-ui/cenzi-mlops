"""Simulación de una semana de operación de Cenzi (23 al 29 de noviembre de 2026).

La API real (uvicorn + artefacto del modelo) atiende tráfico sintético por HTTP
con reloj simulado. El monitor no conoce de antemano los eventos: los detecta
con las reglas de monitoreo/alertas.yaml sobre ventanas de 5 minutos.

Eventos inyectados (el monitor no los conoce):
  E1  mié 25-nov 15:20  el proceso de la API muere (falla de memoria simulada con SIGKILL)
  E2  jue 26-nov 10:00  lanzamiento de Cenzi Plus y cobro con CoDi/DiMo/QR: el tráfico
                        con vocabulario nuevo sube de 0 % a 25 % en 24 h

Respuestas automáticas (runbooks):
  RB-01  reinicio automático del proceso cuando AL-DISP-01 se dispara
  RB-03  drift: se exportan las consultas escaladas para etiquetado; el lote
         etiquetado entra al pipeline (PR -> CI -> compuertas -> release -> PR de
         promoción). La promoción aprobada se aplica el sáb 28-nov 12:00 (v1.2.0).

Salidas en operacion/salida/: ventanas_5min.csv, alertas.csv, incidentes.json,
resumen.json, bitacora_api.jsonl (bitácora de auditoría real de la API) y gráficas.

Uso:
  python -m operacion.simular_operacion --modelo-inicial artefactos_v110/cenzi_model.joblib \
      --modelo-nuevo artefactos_v120/cenzi_model.joblib
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import signal
import subprocess
import sys
import time
from collections import Counter, deque
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import requests

from monitoreo.metricas import (
    GestorAlertas,
    leer_alertas,
    proporciones,
    psi,
    tasa_oov,
    terminos_emergentes,
    tokens,
    wilson_superior,
)
from pipeline.generar_dataset import variante

RAIZ = Path(__file__).resolve().parents[1]
SALIDA = RAIZ / "operacion" / "salida"
INICIO = datetime(2026, 11, 23, 0, 0)
FIN = datetime(2026, 11, 30, 0, 0)
VENTANA = timedelta(minutes=5)
CAIDA = datetime(2026, 11, 25, 15, 20)
LANZAMIENTO = datetime(2026, 11, 26, 10, 0)
PROMOCION = datetime(2026, 11, 28, 12, 0)
PUERTO = 8010
SOLICITUDES_DIA = 5400                      # ≈ 162 mil al mes (escenario E1 de la Actividad 9)
FRACCION_AUDITORIA = 0.10

FUERA_DOMINIO = ["receta de pastel de chocolate", "quién ganó el partido de ayer", "What is the weather today",
                 "cómo se hace una tabla en excel", "recomiéndame una película", "cuál es la capital de francia"]
SENSIBLES = ["mi tarjeta es 4152 3135 7788 9012 y no pasa", "deposité a la clabe 012180001234567891",
             "mi curp es GOML850101HQTRRS09 para el trámite"]


# ---------------------------------------------------------------------------
class Api:
    """Arranca y detiene el proceso real de la API con un artefacto dado."""

    def __init__(self, bitacora: Path):
        self.proc: subprocess.Popen | None = None
        self.bitacora = bitacora.open("a", encoding="utf-8")
        self.modelo: Path | None = None

    def iniciar(self, modelo: Path, commit: str) -> float:
        self.modelo = modelo
        t0 = time.time()
        env = dict(os.environ, CENZI_MODEL_PATH=str(modelo), CENZI_COMMIT=commit, CENZI_ENV="simulacion",
                   PYTHONPATH=str(RAIZ))
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PUERTO),
                                      "--no-access-log"], cwd=RAIZ, env=env, stdout=self.bitacora,
                                     stderr=subprocess.STDOUT)
        while time.time() - t0 < 30:
            try:
                if requests.get(f"http://127.0.0.1:{PUERTO}/ready", timeout=1).status_code == 200:
                    return time.time() - t0
            except requests.RequestException:
                time.sleep(0.1)
        raise RuntimeError("la API no arrancó")

    def matar(self) -> None:
        if self.proc:
            self.proc.send_signal(signal.SIGKILL)
            self.proc.wait()

    def detener(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait()


# ---------------------------------------------------------------------------
def leer(ruta: Path) -> list[dict]:
    with ruta.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def frases_por_grupo(filas: list[dict]) -> list[tuple[str, str, str]]:
    """(frase original, intención, acción) de cada frase base."""
    vistos, out = set(), []
    for f in filas:
        if f["frase_base"] not in vistos and f.get("estilo", "original") == "original":
            vistos.add(f["frase_base"])
            out.append((f["texto"], f["intencion"], f["accion"]))
    return out


def volumen_por_ventana(t: datetime, rng: random.Random) -> int:
    """Curva diaria (pico 12–14 h y 18–20 h) con menos tráfico el fin de semana."""
    h = t.hour + t.minute / 60
    curva = 0.15 + 0.85 * (math.exp(-((h - 12.5) ** 2) / 8) + 0.7 * math.exp(-((h - 19) ** 2) / 5))
    factor = 0.65 if t.weekday() >= 5 else 1.0
    media = SOLICITUDES_DIA / 288 * curva / CURVA_MEDIA * factor
    return max(0, int(rng.gauss(media, math.sqrt(max(media, 1)))))


CURVA_MEDIA = sum(0.15 + 0.85 * (math.exp(-((h / 12 - 12.5) ** 2) / 8) + 0.7 * math.exp(-((h / 12 - 19) ** 2) / 5))
                  for h in range(288)) / 288


def fraccion_productos(t: datetime) -> float:
    if t < LANZAMIENTO:
        return 0.0
    return min(0.25, 0.25 * (t - LANZAMIENTO).total_seconds() / 86400)


def generar_consulta(t: datetime, rng: random.Random, base, sondas, productos) -> dict:
    u = rng.random()
    if u < fraccion_productos(t):
        texto, intencion, accion = rng.choice(productos)
        tipo = "producto_nuevo"
    elif u < fraccion_productos(t) + 0.015:
        return {"texto": rng.choice(FUERA_DOMINIO), "intencion": "fuera_dominio", "accion": "escalar", "tipo": "fuera"}
    elif u < fraccion_productos(t) + 0.020:
        return {"texto": rng.choice(SENSIBLES), "intencion": "dato_sensible", "accion": "escalar", "tipo": "sensible"}
    elif u < fraccion_productos(t) + 0.050:
        s = rng.choice(sondas)
        return {"texto": s["texto"], "intencion": s["intencion"], "accion": "responder", "tipo": "estilo_" + s["grupo"]}
    else:
        texto, intencion, accion = rng.choice(base)
        tipo = "base"
    v, _ = variante(texto, rng) if rng.random() < 0.8 else (texto, "original")
    return {"texto": v, "intencion": intencion, "accion": accion, "tipo": tipo}


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo-inicial", required=True, type=Path)
    ap.add_argument("--modelo-nuevo", required=True, type=Path)
    ap.add_argument("--semilla", type=int, default=2611)
    a = ap.parse_args()
    rng = random.Random(a.semilla)
    SALIDA.mkdir(parents=True, exist_ok=True)
    for f in SALIDA.glob("*"):
        if f.is_file():
            f.unlink()

    prueba = [f for f in leer(RAIZ / "artefactos" / "conjunto_prueba.csv") if f["origen"] == "base"]
    base = frases_por_grupo(prueba)
    sondas = leer(RAIZ / "data" / "sondas_equidad.csv")
    productos = [(f["texto"], f["intencion"], f["accion"]) for f in leer(RAIZ / "operacion" / "trafico_productos_nuevos.csv")]
    config_alertas = leer_alertas()
    reglas, inhibiciones = config_alertas["alertas"], config_alertas.get("inhibiciones", [])
    conocidos: set[str] = set()                 # términos frecuentes fuera del vocabulario en la línea base (48 h)
    FIN_LINEA_BASE = INICIO + timedelta(hours=48)

    def vocab(modelo: Path) -> set[str]:
        pipe = joblib.load(modelo)["pipeline"]
        return {w for w in pipe.named_steps["tfidf"].transformer_list[0][1].vocabulary_ if " " not in w}

    def ref_confianza(modelo: Path) -> list[float]:
        m = json.loads((modelo.parent / "metricas.json").read_text(encoding="utf-8"))
        return m["referencia_confianza"]["proporciones"], m["referencia_confianza"]["cubetas"]

    api = Api(SALIDA / "bitacora_api.jsonl")
    modelo_actual = a.modelo_inicial
    version_actual = joblib.load(modelo_actual)["version"]
    arranques = [{"utc_sim": INICIO.isoformat(), "version": version_actual,
                  "segundos": round(api.iniciar(modelo_actual, f"v{version_actual}"), 2), "motivo": "inicio"}]
    vocabulario = vocab(modelo_actual)
    referencia, cubetas = ref_confianza(modelo_actual)

    sesion = requests.Session()
    ventanas, incidentes = [], []
    historial: deque = deque(maxlen=72)        # 6 h de ventanas de 5 min
    gestor = GestorAlertas(reglas, inhibiciones)
    vistos_base: Counter = Counter()
    caida_hecha = promocion_hecha = False
    escaladas_para_etiquetar: list[dict] = []
    t = INICIO
    t_real0 = time.time()

    while t < FIN:
        # ---------------- eventos inyectados ----------------
        if not caida_hecha and t >= CAIDA:
            api.matar()
            caida_hecha = True
            incidentes.append({"id": "INC-01", "tipo": "caida_proceso", "inicio_sim": t.isoformat()})
        if not promocion_hecha and t >= PROMOCION:
            api.detener()
            modelo_actual = a.modelo_nuevo
            version_actual = joblib.load(modelo_actual)["version"]
            seg = api.iniciar(modelo_actual, f"v{version_actual}")
            arranques.append({"utc_sim": t.isoformat(), "version": version_actual, "segundos": round(seg, 2),
                              "motivo": "promocion GitOps (PR aprobado)"})
            vocabulario = vocab(modelo_actual)
            referencia, cubetas = ref_confianza(modelo_actual)
            conocidos -= vocabulario
            promocion_hecha = True
            historial.clear()

        # ---------------- tráfico de la ventana ----------------
        n = volumen_por_ventana(t, rng)
        reg = []
        for _ in range(n):
            q = generar_consulta(t, rng, base, sondas, productos)
            t0 = time.perf_counter()
            try:
                r = sesion.post(f"http://127.0.0.1:{PUERTO}/v1/clasificar", json={"texto": q["texto"], "canal": "app"},
                                timeout=2)
                ms = (time.perf_counter() - t0) * 1000 + rng.uniform(40, 120)   # + red cliente-servidor simulada
                d = r.json() if r.status_code == 200 else {}
                ok = r.status_code < 500
            except requests.RequestException:
                ms, d, ok = 2000.0, {}, False
            reg.append({**q, "ok": ok, "ms": ms, "pred": d.get("intencion"), "accion_pred": d.get("accion"),
                        "confianza": d.get("confianza"), "motivo": d.get("motivo"),
                        "auditada": rng.random() < FRACCION_AUDITORIA})
            if d.get("accion") == "escalar" and d.get("motivo") == "confianza_baja":
                escaladas_para_etiquetar.append({"utc_sim": t.isoformat(), "texto": q["texto"]})

        # ---------------- métricas de la ventana ----------------
        exitos = [x for x in reg if x["ok"]]
        responde = [x for x in exitos if x["accion_pred"] == "responder"]
        auditadas = [x for x in responde if x["auditada"]]
        fila = {
            "inicio": t.isoformat(), "version": version_actual, "solicitudes": n, "errores": n - len(exitos),
            "disponibilidad": len(exitos) / n if n else 1.0,
            "p95_ms": sorted(x["ms"] for x in reg)[max(int(0.95 * n) - 1, 0)] if n else 0.0,
            "respondidas": len(responde), "cobertura": len(responde) / len(exitos) if exitos else float("nan"),
            "auditadas": len(auditadas), "auditadas_ok": sum(x["pred"] == x["intencion"] for x in auditadas),
            "equivocadas_reales": sum(x["pred"] != x["intencion"] for x in responde),
            "producto_nuevo": sum(x["tipo"] == "producto_nuevo" for x in reg),
            "producto_respondidas_ok": sum(x["tipo"] == "producto_nuevo" and x["pred"] == x["intencion"] for x in responde),
            "sensibles_escalados": sum(x["tipo"] in ("sensible", "fuera") and x["accion_pred"] == "escalar" for x in exitos),
            "sensibles": sum(x["tipo"] in ("sensible", "fuera") for x in exitos),
            "quejas_reales": sum(x["accion"] == "escalar" and x["tipo"] in ("base", "producto_nuevo") for x in exitos),
            "quejas_escaladas": sum(x["accion"] == "escalar" and x["tipo"] in ("base", "producto_nuevo")
                                    and x["accion_pred"] == "escalar" for x in exitos),
        }
        fila["_conf"] = [x["confianza"] for x in exitos if x["confianza"] is not None]
        fila["_textos"] = [x["texto"] for x in exitos]
        historial.append(fila)

        # ---------------- evaluación de alertas ----------------
        ult_hora = list(historial)[-12:]
        sol_h = sum(v["solicitudes"] for v in ult_hora)
        conf_6h = [c for v in historial for c in v["_conf"]]
        exitos_6h = sum(v["solicitudes"] - v["errores"] for v in historial)
        aud = sum(v["auditadas"] for v in historial)
        valores = {
            "disponibilidad_1h": (sol_h - sum(v["errores"] for v in ult_hora)) / sol_h if sol_h else 1.0,
            # la disponibilidad se evalúa también en la ventana actual para el reinicio automático (RB-01)
            "p95_ms_1h": sorted(x for v in ult_hora for x in [v["p95_ms"]])[-1] if ult_hora else 0.0,
            "acierto_auditoria_6h": sum(v["auditadas_ok"] for v in historial) / aud if aud else float("nan"),
            "acierto_auditoria_6h_wsup": (wilson_superior(sum(v["auditadas_ok"] for v in historial), aud)
                                          if aud >= 30 else float("nan")),
            "psi_confianza_6h": psi(referencia, proporciones(conf_6h, cubetas)) if len(conf_6h) >= 500 else float("nan"),
            "oov_6h": tasa_oov([x for v in historial for x in v["_textos"]], vocabulario),
            "terminos_emergentes_6h": len(emergentes := terminos_emergentes(
                [x for v in historial for x in v["_textos"]], vocabulario, conocidos)) if t >= FIN_LINEA_BASE else 0,
            "cobertura_6h": (sum(v["respondidas"] for v in historial) / exitos_6h if exitos_6h >= 300 else float("nan")),
        }
        if t < FIN_LINEA_BASE:
            # línea base: términos fuera del vocabulario que se repiten al menos 3 veces en las primeras 48 h
            vistos_base.update(w for x in fila["_textos"] for w in tokens(x) if w not in vocabulario)
            conocidos = {w for w, c in vistos_base.items() if c >= 3}
            emergentes = []
        fila.update({k: round(v, 4) if isinstance(v, float) and not math.isnan(v) else v for k, v in valores.items()})
        fila["emergentes"] = " ".join(emergentes[:12])
        nuevas, _ = gestor.evaluar(t, valores)
        disparadas = gestor.activas
        fila["alertas_activas"] = " ".join(sorted(disparadas))

        # ---------------- respuesta automatizada ----------------
        if "AL-DISP-01" in disparadas and api.proc and api.proc.poll() is not None:
            # RB-01: el proceso no responde -> reinicio automático con el mismo artefacto
            seg = api.iniciar(modelo_actual, f"v{version_actual}")
            arranques.append({"utc_sim": (t + VENTANA).isoformat(), "version": version_actual,
                              "segundos": round(seg, 2), "motivo": "RB-01 reinicio automático"})
            for inc in incidentes:
                if inc["id"] == "INC-01" and "recuperado_sim" not in inc:
                    inc.update({"detectado_sim": t.isoformat(), "recuperado_sim": (t + VENTANA).isoformat(),
                                "runbook": "RB-01", "accion": "reinicio automático del proceso"})
        if ("AL-DRF-01" in disparadas or "AL-DRF-02" in disparadas or "AL-COB-01" in disparadas) \
                and not any(i["id"] == "INC-02" for i in incidentes):
            incidentes.append({"id": "INC-02", "tipo": "drift_vocabulario", "inicio_sim": LANZAMIENTO.isoformat(),
                               "detectado_sim": t.isoformat(),
                               "alertas": sorted(k for k in disparadas if k.startswith(("AL-DRF", "AL-COB"))),
                               "terminos_emergentes": emergentes,
                               "consultas_para_etiquetar": len(escaladas_para_etiquetar),
                               "runbook": "RB-03", "accion": "exportar consultas escaladas para etiquetado -> "
                               "lote data/lotes/2026-11_productos_nuevos.csv -> PR v1.2.0 -> CI/compuertas -> "
                               "release -> PR de promoción aprobado", "promovido_sim": PROMOCION.isoformat()})
        ventanas.append({k: v for k, v in fila.items() if not k.startswith("_")})
        t += VENTANA

    api.detener()
    alertas_log = gestor.historial + [dict(al, fin_sim="abierta") for al in gestor.activas.values()]

    # ---------------- resultados ----------------
    campos = list(ventanas[0].keys())
    with (SALIDA / "ventanas_5min.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(ventanas)
    with (SALIDA / "alertas.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "severidad", "condicion_desde", "inicio_sim", "fin_sim", "valor",
                                          "runbook"])
        w.writeheader()
        w.writerows(sorted(alertas_log, key=lambda x: x["inicio_sim"]))
    with (SALIDA / "escaladas_para_etiquetar.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["utc_sim", "texto"])
        w.writeheader()
        w.writerows(escaladas_para_etiquetar[-2000:])

    def agregado(vs):
        sol = sum(v["solicitudes"] for v in vs)
        ok = sol - sum(v["errores"] for v in vs)
        resp = sum(v["respondidas"] for v in vs)
        aud = sum(v["auditadas"] for v in vs)
        prod = sum(v["producto_nuevo"] for v in vs)
        return {"solicitudes": sol, "disponibilidad": ok / sol if sol else None, "cobertura": resp / ok if ok else None,
                "acierto_auditoria": sum(v["auditadas_ok"] for v in vs) / aud if aud else None,
                "acierto_real": 1 - sum(v["equivocadas_reales"] for v in vs) / resp if resp else None,
                "error_total_real": sum(v["equivocadas_reales"] for v in vs) / ok if ok else None,
                "producto_nuevo": prod,
                "producto_resuelto": sum(v["producto_respondidas_ok"] for v in vs) / prod if prod else None,
                "quejas_escaladas": (sum(v["quejas_escaladas"] for v in vs) / max(sum(v["quejas_reales"] for v in vs), 1)),
                "ventanas_p95_sobre_slo": sum(v["p95_ms"] > 400 for v in vs)}

    por_dia = {}
    for v in ventanas:
        por_dia.setdefault(v["inicio"][:10], []).append(v)
    tras_lanz = [v for v in ventanas if v["inicio"] >= (LANZAMIENTO + timedelta(hours=24)).isoformat()]
    resumen = {
        "semana": agregado(ventanas),
        "por_dia": {d: agregado(vs) for d, vs in por_dia.items()},
        "antes_lanzamiento": agregado([v for v in ventanas if v["inicio"] < LANZAMIENTO.isoformat()]),
        "drift_con_v1_1": agregado([v for v in tras_lanz if v["inicio"] < PROMOCION.isoformat()]),
        "drift_con_v1_2": agregado([v for v in ventanas if v["inicio"] >= PROMOCION.isoformat()]),
        "arranques": arranques, "incidentes": incidentes,
        "alertas": {"notificaciones": len(alertas_log),
                    "por_id": dict(Counter(a["id"] for a in alertas_log))},
        "segundos_reales": round(time.time() - t_real0, 1),
    }
    (SALIDA / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    (SALIDA / "incidentes.json").write_text(json.dumps(incidentes, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: resumen[k] for k in ("semana", "antes_lanzamiento", "drift_con_v1_1", "drift_con_v1_2",
                                              "alertas", "segundos_reales")}, ensure_ascii=False, indent=1))
    print(json.dumps(incidentes, ensure_ascii=False, indent=1))
    _ = tokens  # reexportado para pruebas


if __name__ == "__main__":
    main()
