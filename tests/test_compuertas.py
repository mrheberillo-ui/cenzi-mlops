"""Pruebas unitarias de las compuertas de calidad (sin entrenar)."""
import copy

from pipeline.compuertas import evaluar
from pipeline.comun import leer_params

METRICAS = {
    "version_modelo": "9.9.9", "commit": "abc1234",
    "resumen": {"acierto_respondidas": 0.95, "cobertura": 0.60, "error_total": 0.03, "quejas_escaladas": 0.97,
                "equidad_ratio_min": 0.90, "latencia_p95_ms": 3.0},
    "prueba_base": {"acierto_respondidas": 0.95, "cobertura": 0.60, "f1_macro_modelo": 0.80,
                    "ids_respuesta_equivocada": ["C1", "C2"]},
    "sondas_equidad": {"falsos_escalamientos_regla": 0.0},
}
REGISTRO = {"campeon": "1.0.0", "versiones": [
    {"version": "1.0.0", "prueba_base": {"acierto_respondidas": 0.95, "cobertura": 0.60, "f1_macro_modelo": 0.80,
                                         "ids_respuesta_equivocada": ["C1", "C2"]}}]}


def test_G01_candidato_bueno_aprueba():
    assert evaluar(METRICAS, leer_params(), REGISTRO)["aprobado"]


def test_G02_acierto_bajo_rechaza():
    m = copy.deepcopy(METRICAS)
    m["resumen"]["acierto_respondidas"] = 0.85
    assert not evaluar(m, leer_params(), REGISTRO)["aprobado"]


def test_G03_regresion_de_cobertura_rechaza():
    m = copy.deepcopy(METRICAS)
    m["prueba_base"]["cobertura"] = 0.50          # -10 pp contra el campeón
    res = evaluar(m, leer_params(), REGISTRO)
    assert not res["aprobado"]
    assert any(c["compuerta"].startswith("Cobertura vs") and not c["ok"] for c in res["compuertas"])


def test_G04_sin_campeon_no_aplica_no_regresion():
    res = evaluar(METRICAS, leer_params(), {"campeon": None, "versiones": []})
    assert not any(" vs v" in c["compuerta"] for c in res["compuertas"])


def test_G05_mas_errores_significativos_rechaza():
    m = copy.deepcopy(METRICAS)
    m["prueba_base"]["ids_respuesta_equivocada"] = ["C1", "C2"] + [f"N{i}" for i in range(8)]   # +8 / −0
    assert not evaluar(m, leer_params(), REGISTRO)["aprobado"]


def test_G06_mcnemar():
    from pipeline.compuertas import mcnemar_una_cola
    assert mcnemar_una_cola(0, 0) == 1.0
    assert mcnemar_una_cola(8, 0) < 0.01
    assert mcnemar_una_cola(3, 3) > 0.5
