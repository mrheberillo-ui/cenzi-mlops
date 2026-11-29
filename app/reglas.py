"""Reglas de negocio que se aplican antes y después del modelo.

El modelo decide la intención; estas reglas deciden si es seguro responder:
- Datos sensibles (tarjeta, CLABE, CURP): se escalan y no se registran en texto claro.
- Palabras de queja o de aclaración: se escalan aunque el modelo tenga confianza alta.
- Texto sin letras suficientes (sólo números, símbolos o emojis): se escala.
"""
from __future__ import annotations

import re
import unicodedata

PATRON_TARJETA = re.compile(r"\b\d(?:[ -]?\d){14,15}\b")
PATRON_CLABE = re.compile(r"\b\d{18}\b")
PATRON_CURP = re.compile(r"\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b", re.IGNORECASE)

# Patrones de escalamiento sobre el texto normalizado (minúsculas, sin acentos).
# v1.1.0: se usan límites de palabra (\b). En la v1.0.0 la búsqueda era por
# subcadena y «molest», «engan» o «robo» escalaban consultas benignas como
# «disculpe la molestia» o «cuánto es el enganche» (hallazgo de la auditoría de
# equidad; ver data/sondas_equidad.csv y la compuerta de falsos escalamientos).
PATRONES_ESCALAR = tuple(re.compile(p) for p in (
    r"\bqueja", r"\bcondusef\b", r"\bsupervisor", r"\bgerente\b", r"\bdemand[ao]", r"\babogad[oa]",
    r"\bprofeco\b", r"\bmaltrat", r"\bgroser[oa]", r"\bamenaz", r"\bacos[oa]n?\b", r"\bacosando\b",
    r"\bengan(o|a|aron|ado|ada|an)\b", r"\bfraude", r"\brob(o|aron|ado|ada)\b",
    r"\bno reconozco\b", r"\bcobro indebido", r"\bcargo indebido", r"\bme cobraron de mas\b",
    r"\bcobraron doble\b", r"\bdescontaron dos veces\b", r"\baclaracion",
    # sentimiento negativo (léxico ajustado con el conjunto de validación, no con el de prueba)
    r"\bpesim", r"\bmala atencion\b", r"\bmal servicio\b", r"\bterrible", r"\bhorrible", r"\bhart[oa]s?\b",
    r"\bmolest(o|a|os|as|an|ando)\b", r"\bindignad", r"\binaceptable", r"\bverguenza\b",
))


def normalizar(texto: str) -> str:
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return " ".join(sin_acentos.lower().split())


def contiene_datos_sensibles(texto: str) -> bool:
    return bool(PATRON_TARJETA.search(texto) or PATRON_CLABE.search(texto) or PATRON_CURP.search(texto))


def enmascarar(texto: str) -> str:
    """Oculta datos sensibles antes de escribir el texto en la bitácora."""
    texto = PATRON_CURP.sub("[CURP]", texto)
    texto = PATRON_CLABE.sub("[CLABE]", texto)
    return PATRON_TARJETA.sub("[TARJETA]", texto)


def palabra_de_escalamiento(texto: str) -> str | None:
    t = normalizar(texto)
    for patron in PATRONES_ESCALAR:
        m = patron.search(t)
        if m:
            return m.group(0)
    return None


def letras_suficientes(texto: str, minimo: int = 3) -> bool:
    return sum(c.isalpha() for c in texto) >= minimo
