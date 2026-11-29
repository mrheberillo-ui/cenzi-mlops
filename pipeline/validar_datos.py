"""Etapa 1 del pipeline: validación de datos (contrato de datos).

Se ejecuta en CI antes de entrenar. Si una regla crítica falla, el pipeline se
detiene y el modelo no se entrena. Reglas:

  D01 esquema: columnas obligatorias presentes
  D02 sin textos vacíos ni identificadores repetidos
  D03 cada intención existe en el catálogo de respuestas aprobadas
  D04 la acción de cada fila coincide con la del catálogo
  D05 sin etiquetas contradictorias (mismo texto con dos intenciones)
  D06 cada frase base pertenece a una sola intención (evita fuga entre conjuntos)
  D07 balance: la clase menor tiene al menos 50 % de la mayor
  D08 sin datos personales sensibles (tarjeta, CLABE, CURP) en los textos
  D09 longitud de texto entre 2 y 500 caracteres
  D10 integridad: el SHA-256 y el número de filas coinciden con data/manifiesto.json
  D11 (aviso) vocabulario nuevo de cada lote respecto del dataset base

Uso:  python -m pipeline.validar_datos [--actualizar-manifiesto]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict

from app import reglas
from pipeline.comun import ARTEFACTOS, RAIZ, escribir_json, leer_csv, leer_params, sha256

COLUMNAS = {"id", "texto", "intencion", "accion", "frase_base"}
MANIFIESTO = RAIZ / "data" / "manifiesto.json"


def vocabulario(textos: list[str]) -> set[str]:
    return {t for x in textos for t in re.findall(r"[a-zñ]+", reglas.normalizar(x)) if len(t) > 2}


def validar(params: dict | None = None) -> dict:
    P = params or leer_params()
    pd_ = P["datos"]
    catalogo = {r["intencion"]: r["accion"] for r in leer_csv(RAIZ / pd_["respuestas"])}
    archivos = [pd_["base"], *(pd_.get("lotes") or [])]
    manifiesto = json.loads(MANIFIESTO.read_text(encoding="utf-8")) if MANIFIESTO.exists() else {}
    resultados: list[dict] = []

    def regla(codigo: str, descripcion: str, ok: bool, detalle: str = "", critica: bool = True):
        resultados.append({"regla": codigo, "descripcion": descripcion, "ok": bool(ok),
                           "critica": critica, "detalle": detalle})

    todas: list[dict] = []
    for archivo in archivos:
        filas = leer_csv(RAIZ / archivo)
        faltan = COLUMNAS - set(filas[0].keys()) if filas else COLUMNAS
        regla("D01", f"esquema de {archivo}", not faltan, f"faltan: {sorted(faltan)}" if faltan else "ok")
        info = manifiesto.get(archivo)
        ok = info is not None and info["sha256"] == sha256(RAIZ / archivo) and info["filas"] == len(filas)
        regla("D10", f"integridad de {archivo} contra el manifiesto", ok,
              "coincide" if ok else "el archivo cambió sin actualizar data/manifiesto.json")
        todas += [dict(f, _archivo=archivo) for f in filas]

    vacios = [f["id"] for f in todas if not f["texto"].strip()]
    repetidos = [k for k, v in Counter(f["id"] for f in todas).items() if v > 1]
    regla("D02", "sin textos vacíos ni ids repetidos", not vacios and not repetidos,
          f"vacíos {len(vacios)} · ids repetidos {len(repetidos)}")

    fuera = sorted({f["intencion"] for f in todas} - set(catalogo))
    regla("D03", "intenciones dentro del catálogo", not fuera, f"fuera del catálogo: {fuera}" if fuera else "13/13")

    malas = [f["id"] for f in todas if catalogo.get(f["intencion"]) != f["accion"]]
    regla("D04", "acción consistente con el catálogo", not malas, f"{len(malas)} filas inconsistentes")

    por_texto = defaultdict(set)
    for f in todas:
        por_texto[reglas.normalizar(f["texto"])].add(f["intencion"])
    conflictos = {t: s for t, s in por_texto.items() if len(s) > 1}
    regla("D05", "sin etiquetas contradictorias", not conflictos, f"{len(conflictos)} textos con dos intenciones")

    por_grupo = defaultdict(set)
    for f in todas:
        por_grupo[f["frase_base"]].add(f["intencion"])
    cruzados = [g for g, s in por_grupo.items() if len(s) > 1]
    regla("D06", "cada frase base en una sola intención", not cruzados, f"{len(cruzados)} grupos cruzados")

    conteo = Counter(f["intencion"] for f in todas)
    ratio = min(conteo.values()) / max(conteo.values())
    regla("D07", "balance de clases >= 0.50", ratio >= 0.5, f"min/max = {ratio:.2f}")

    pii = [f["id"] for f in todas if reglas.contiene_datos_sensibles(f["texto"])]
    regla("D08", "sin datos personales sensibles", not pii, f"{len(pii)} textos con tarjeta/CLABE/CURP")

    largos = [f["id"] for f in todas if not 2 <= len(f["texto"]) <= 500]
    regla("D09", "longitud entre 2 y 500 caracteres", not largos, f"{len(largos)} fuera de rango")

    vocab_base = vocabulario([f["texto"] for f in todas if f["_archivo"] == pd_["base"]])
    for lote in pd_.get("lotes") or []:
        v = vocabulario([f["texto"] for f in todas if f["_archivo"] == lote])
        nuevas = sorted(v - vocab_base)
        regla("D11", f"vocabulario nuevo en {lote}", True,
              f"{len(nuevas)} de {len(v)} términos no aparecen en la base ({len(nuevas)/max(len(v),1):.0%}): "
              + ", ".join(nuevas[:12]), critica=False)

    criticas_fallidas = [r for r in resultados if r["critica"] and not r["ok"]]
    return {"ok": not criticas_fallidas, "filas": len(todas), "por_intencion": dict(sorted(conteo.items())),
            "reglas": resultados}


def actualizar_manifiesto(params: dict | None = None) -> None:
    P = params or leer_params()
    archivos = [P["datos"]["base"], *(P["datos"].get("lotes") or []), P["datos"]["respuestas"],
                P["datos"]["sondas_equidad"]]
    previo = json.loads(MANIFIESTO.read_text(encoding="utf-8")) if MANIFIESTO.exists() else {}
    for a in archivos:
        previo[a] = {"sha256": sha256(RAIZ / a), "filas": len(leer_csv(RAIZ / a))}
    escribir_json(MANIFIESTO, dict(sorted(previo.items())))
    print(f"Manifiesto actualizado: {MANIFIESTO.relative_to(RAIZ)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--actualizar-manifiesto", action="store_true")
    args = ap.parse_args()
    if args.actualizar_manifiesto:
        actualizar_manifiesto()
    r = validar()
    escribir_json(ARTEFACTOS / "validacion_datos.json", r)
    for x in r["reglas"]:
        marca = "OK " if x["ok"] else ("ERR" if x["critica"] else "AVI")
        print(f"[{marca}] {x['regla']} {x['descripcion']}: {x['detalle']}")
    print(f"Validación de datos: {'APROBADA' if r['ok'] else 'RECHAZADA'} ({r['filas']} filas)")
    sys.exit(0 if r["ok"] else 1)


if __name__ == "__main__":
    main()
