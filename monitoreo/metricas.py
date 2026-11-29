"""Cálculos de monitoreo compartidos por la sonda de producción y la simulación de operación."""
from __future__ import annotations

import math
import operator
import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
OPERADORES = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge}


def leer_alertas() -> dict:
    return yaml.safe_load((RAIZ / "monitoreo" / "alertas.yaml").read_text(encoding="utf-8"))


def psi(referencia: list[float], actual: list[float], eps: float = 1e-4) -> float:
    """Population Stability Index entre dos distribuciones por cubetas (proporciones)."""
    total = 0.0
    for r, a in zip(referencia, actual, strict=True):
        r, a = max(r, eps), max(a, eps)
        total += (a - r) * math.log(a / r)
    return total


def proporciones(confianzas: list[float], cubetas: list[float]) -> list[float]:
    bordes = (0.0, *cubetas)
    n = max(len(confianzas), 1)
    return [sum(lo < c <= hi for c in confianzas) / n for lo, hi in zip(bordes[:-1], bordes[1:], strict=True)]


def tokens(texto: str) -> list[str]:
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return [w for w in re.findall(r"[a-zñ]+", t) if len(w) > 2]


def tasa_oov(textos: list[str], vocabulario: set[str]) -> float:
    toks = [w for t in textos for w in tokens(t)]
    return sum(w not in vocabulario for w in toks) / max(len(toks), 1)


def wilson_superior(aciertos: int, n: int, z: float = 1.96) -> float:
    """Límite superior del intervalo de Wilson al 95 %: alerta sólo si hay evidencia de acierto < meta."""
    if n == 0:
        return float("nan")
    p = aciertos / n
    centro = p + z * z / (2 * n)
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centro + margen) / (1 + z * z / n)


def terminos_emergentes(textos: list[str], vocabulario: set[str], conocidos: set[str], minimo: int = 10) -> list[str]:
    """Términos fuera del vocabulario del modelo que se repiten (>= minimo) y no eran frecuentes en la línea base.

    Los errores de tecleo son aleatorios y casi no se repiten; un producto o un tema nuevo sí.
    """
    from collections import Counter
    c = Counter(w for t in textos for w in tokens(t) if w not in vocabulario)
    return sorted(w for w, n in c.items() if n >= minimo and w not in conocidos)


def evaluar_alertas(valores: dict, reglas: list[dict], inhibiciones: list[dict] | None = None) -> list[dict]:
    """Devuelve las alertas disparadas: [{id, metrica, valor, condicion, severidad, runbook}].

    inhibiciones: [{si: AL-DISP-01, suprime: [AL-LAT-01]}] evita notificar síntomas de una misma causa.
    """
    disparadas = []
    for r in reglas:
        v = valores.get(r["metrica"])
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        op, limite = r["condicion"].split()
        if OPERADORES[op](v, float(limite)):
            disparadas.append({**r, "valor": v})
    ids = {d["id"] for d in disparadas}
    suprimidas = {x for i in inhibiciones or [] if i["si"] in ids for x in i["suprime"]}
    return [d for d in disparadas if d["id"] not in suprimidas]


class GestorAlertas:
    """Máquina de estados de las alertas con persistencia («para») y enfriamiento.

    - Una alerta se NOTIFICA cuando su condición se cumple de forma continua durante `para_min`.
    - Se RESUELVE cuando la condición deja de cumplirse durante `enfriamiento_min`.
    Así se evitan notificaciones por picos aislados (ruido) y el «aleteo» de una alerta
    que entra y sale del umbral.
    """

    def __init__(self, reglas: list[dict], inhibiciones: list[dict] | None = None):
        self.reglas = {r["id"]: r for r in reglas}
        self.inhibiciones = inhibiciones or []
        self.pendientes: dict[str, object] = {}      # id -> momento en que la condición empezó a cumplirse
        self.activas: dict[str, dict] = {}
        self.sin_condicion: dict[str, object] = {}   # id -> momento en que la condición dejó de cumplirse
        self.historial: list[dict] = []

    def evaluar(self, t, valores: dict) -> tuple[list[dict], list[dict]]:
        cumplen = {d["id"]: d for d in evaluar_alertas(valores, list(self.reglas.values()), self.inhibiciones)}
        nuevas, resueltas = [], []
        for aid, d in cumplen.items():
            self.sin_condicion.pop(aid, None)
            if aid in self.activas:
                continue
            inicio = self.pendientes.setdefault(aid, t)
            if (t - inicio).total_seconds() / 60 >= self.reglas[aid].get("para_min", 0):
                al = {"id": aid, "severidad": d["severidad"], "condicion_desde": inicio.isoformat(),
                      "inicio_sim": t.isoformat(), "valor": round(float(d["valor"]), 4), "runbook": d["runbook"]}
                self.activas[aid] = al
                self.pendientes.pop(aid, None)
                nuevas.append(al)
        for aid in list(self.pendientes):
            if aid not in cumplen:
                self.pendientes.pop(aid)
        for aid in list(self.activas):
            if aid in cumplen:
                continue
            desde = self.sin_condicion.setdefault(aid, t)
            if (t - desde).total_seconds() / 60 >= self.reglas[aid].get("enfriamiento_min", 0):
                al = self.activas.pop(aid)
                al["fin_sim"] = t.isoformat()
                self.sin_condicion.pop(aid, None)
                self.historial.append(al)
                resueltas.append(al)
        return nuevas, resueltas
