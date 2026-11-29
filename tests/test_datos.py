"""Pruebas de datos: el contrato de datos se valida en CI antes de entrenar."""
import csv
import json

import pytest

from pipeline import validar_datos
from pipeline.comun import RAIZ, leer_params


def test_D_dataset_actual_cumple_el_contrato():
    r = validar_datos.validar()
    fallidas = [x for x in r["reglas"] if x["critica"] and not x["ok"]]
    assert r["ok"], fallidas


def test_D_trece_intenciones_balanceadas():
    r = validar_datos.validar()
    assert len(r["por_intencion"]) == 13
    assert min(r["por_intencion"].values()) / max(r["por_intencion"].values()) >= 0.5


@pytest.fixture
def datos_rotos(tmp_path, monkeypatch):
    """Copia el contrato a un directorio temporal con un lote defectuoso."""
    P = leer_params()
    lote = tmp_path / "lote_roto.csv"
    with lote.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "texto", "intencion", "accion", "frase_base"])
        w.writeheader()
        w.writerow({"id": "X1", "texto": "mi tarjeta 4152 3135 7788 9012", "intencion": "medios_pago",
                    "accion": "responder", "frase_base": "x-1"})
        w.writerow({"id": "X2", "texto": "cuándo es mi fecha de pago", "intencion": "consultar_saldo",
                    "accion": "responder", "frase_base": "x-2"})
        w.writerow({"id": "X3", "texto": "hola", "intencion": "intencion_nueva", "accion": "responder",
                    "frase_base": "x-3"})
    P["datos"]["lotes"] = [str(lote.relative_to(RAIZ)) if lote.is_relative_to(RAIZ) else str(lote)]
    return P


def test_D_detecta_lote_defectuoso(datos_rotos):
    r = validar_datos.validar(datos_rotos)
    fallidas = {x["regla"] for x in r["reglas"] if not x["ok"]}
    assert not r["ok"]
    assert {"D03", "D05", "D08", "D10"} <= fallidas   # catálogo, contradicción, datos sensibles, manifiesto


def test_D_manifiesto_cubre_los_archivos():
    m = json.loads((RAIZ / "data" / "manifiesto.json").read_text(encoding="utf-8"))
    P = leer_params()
    assert P["datos"]["base"] in m and P["datos"]["respuestas"] in m
