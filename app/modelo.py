"""Carga del modelo y lógica de decisión (responder o escalar).

La misma clase la usan la API y el pipeline de evaluación, de modo que las
métricas de las compuertas de calidad miden exactamente lo que se despliega.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np

from . import reglas

INTENCIONES_SENSIBLES = ("queja", "aclaracion")


@dataclass
class Resultado:
    intencion: str
    confianza: float
    accion: str
    motivo: str
    respuesta: str
    alternativas: list[dict]
    latencia_ms: float


def sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with Path(ruta).open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


class ClasificadorCenzi:
    def __init__(self, ruta: Path | None = None, umbral: float | None = None, artefacto: dict | None = None):
        if artefacto is None:
            artefacto = joblib.load(ruta)
            self.sha256 = sha256_archivo(ruta)
        else:
            self.sha256 = "en-memoria"
        self.pipeline = artefacto["pipeline"]
        self.umbral = float(umbral if umbral is not None else artefacto["umbral"])
        self.umbral_sensible: float | None = artefacto.get("umbral_sensible")
        self.respuestas: dict[str, dict] = artefacto["respuestas"]
        self.version: str = artefacto["version"]
        self.metricas: dict = artefacto.get("metricas_prueba", {})
        self.clases: list[str] = [str(c) for c in self.pipeline.classes_]
        self.intenciones_escalar = {k for k, v in self.respuestas.items() if v["accion"] == "escalar"}
        self._idx_sensibles = [self.clases.index(c) for c in INTENCIONES_SENSIBLES if c in self.clases]

    # ------------------------------------------------------------------
    def decidir(self, texto: str, proba: np.ndarray) -> tuple[str, float, str, str]:
        """Regla de decisión: devuelve (intención, confianza, acción, motivo)."""
        i = int(np.argmax(proba))
        intencion, confianza = self.clases[i], float(proba[i])
        if not reglas.letras_suficientes(texto):
            return intencion, confianza, "escalar", "texto_sin_contenido"
        if reglas.contiene_datos_sensibles(texto):
            return intencion, confianza, "escalar", "datos_sensibles"
        if reglas.palabra_de_escalamiento(texto):
            return intencion, confianza, "escalar", "regla_queja_aclaracion"
        if intencion in self.intenciones_escalar:
            return intencion, confianza, "escalar", "intencion_requiere_persona"
        if self.umbral_sensible is not None and float(proba[self._idx_sensibles].sum()) >= self.umbral_sensible:
            return intencion, confianza, "escalar", "riesgo_queja"
        if confianza < self.umbral:
            return intencion, confianza, "escalar", "confianza_baja"
        return intencion, confianza, "responder", "confianza_suficiente"

    def decidir_lote(self, textos: list[str]) -> list[tuple[str, float, str, str]]:
        proba = self.pipeline.predict_proba(textos)
        return [self.decidir(t, p) for t, p in zip(textos, proba, strict=True)]

    # ------------------------------------------------------------------
    def clasificar(self, texto: str) -> Resultado:
        t0 = time.perf_counter()
        proba = self.pipeline.predict_proba([texto])[0]
        intencion, confianza, accion, motivo = self.decidir(texto, proba)
        orden = np.argsort(proba)[::-1]
        alternativas = [{"intencion": self.clases[i], "confianza": round(float(proba[i]), 4)} for i in orden[:3]]

        if accion == "responder":
            respuesta = self.respuestas[intencion]["respuesta"]
        elif motivo == "datos_sensibles":
            respuesta = ("Por tu seguridad no compartas números de tarjeta, CLABE ni CURP en este canal. "
                         "Te comunicamos con un asesor que validará tu identidad.")
        elif motivo in ("regla_queja_aclaracion", "intencion_requiere_persona") and intencion in self.intenciones_escalar:
            respuesta = self.respuestas[intencion]["respuesta"]
        elif motivo in ("regla_queja_aclaracion", "riesgo_queja"):
            respuesta = self.respuestas["queja"]["respuesta"]
        else:
            respuesta = ("No estoy seguro de haber entendido tu consulta. "
                         "Te comunico con una persona de nuestro equipo para ayudarte.")

        return Resultado(intencion=intencion, confianza=round(confianza, 4), accion=accion, motivo=motivo,
                         respuesta=respuesta, alternativas=alternativas,
                         latencia_ms=round((time.perf_counter() - t0) * 1000, 2))
