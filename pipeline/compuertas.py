"""Etapa 3 del pipeline: compuertas de calidad (quality gates).

Compara las métricas del candidato (artefactos/metricas.json) contra:
  - los umbrales absolutos de params.yaml (metas de negocio, equidad, latencia);
  - el campeón vigente en modelos/registro.json (no regresión), medido sobre el
    mismo conjunto de prueba base.
Escribe artefactos/compuertas.json y un resumen en Markdown (que GitHub Actions
muestra en la página de la corrida). Sale con código 1 si alguna compuerta falla.

Uso:  python -m pipeline.compuertas
"""
from __future__ import annotations

import json
import os
import sys

from pipeline.comun import ARTEFACTOS, escribir_json, leer_params, leer_registro


def mcnemar_una_cola(b: int, c: int) -> float:
    """P(X >= b) con X ~ Binomial(b + c, 0.5): ¿el candidato equivoca significativamente más respuestas?"""
    from math import comb
    n = b + c
    if n == 0:
        return 1.0
    return sum(comb(n, k) for k in range(b, n + 1)) / 2 ** n


def evaluar(metricas: dict, params: dict, registro: dict) -> dict:
    c = params["compuertas"]
    r = metricas["resumen"]
    filas = []

    def compuerta(nombre, valor, limite, ok, fmt="{:.1%}"):
        filas.append({"compuerta": nombre, "valor": valor, "limite": limite, "ok": bool(ok),
                      "valor_txt": fmt.format(valor), "limite_txt": limite if isinstance(limite, str) else fmt.format(limite)})

    compuerta("Acierto en lo respondido", r["acierto_respondidas"], c["acierto_respondidas_min"],
              r["acierto_respondidas"] >= c["acierto_respondidas_min"])
    compuerta("Cobertura (contención)", r["cobertura"], c["cobertura_min"], r["cobertura"] >= c["cobertura_min"])
    compuerta("Respuestas equivocadas", r["error_total"], c["error_total_max"], r["error_total"] <= c["error_total_max"])
    compuerta("Quejas/aclaraciones escaladas", r["quejas_escaladas"], c["quejas_escaladas_min"],
              r["quejas_escaladas"] >= c["quejas_escaladas_min"])
    compuerta("Equidad por estilo (ratio mínimo)", r["equidad_ratio_min"], c["equidad_ratio_min"],
              r["equidad_ratio_min"] >= c["equidad_ratio_min"], "{:.2f}")
    compuerta("Latencia p95 por consulta (ms)", r["latencia_p95_ms"], c["latencia_p95_ms_max"],
              r["latencia_p95_ms"] <= c["latencia_p95_ms_max"], "{:.1f}")
    if "falsos_escalamientos_regla_max" in c and metricas.get("sondas_equidad"):
        v = metricas["sondas_equidad"]["falsos_escalamientos_regla"]
        compuerta("Falsos escalamientos por regla (sondas)", v, c["falsos_escalamientos_regla_max"],
                  v <= c["falsos_escalamientos_regla_max"])

    campeon = next((v for v in registro["versiones"] if v["version"] == registro.get("campeon")), None)
    if campeon and campeon["version"] != metricas["version_modelo"]:
        # No inferioridad contra el campeón, sobre el MISMO conjunto de prueba base.
        nr, base, cb = c["no_regresion"], metricas["prueba_base"], campeon["prueba_base"]
        nuevos = set(base["ids_respuesta_equivocada"]) - set(cb["ids_respuesta_equivocada"])
        corregidos = set(cb["ids_respuesta_equivocada"]) - set(base["ids_respuesta_equivocada"])
        p = mcnemar_una_cola(len(nuevos), len(corregidos))
        compuerta(f"Respuestas equivocadas vs v{campeon['version']} (McNemar, p unilateral)", p, nr["alfa_mcnemar"],
                  p >= nr["alfa_mcnemar"], "{:.3f}")
        filas[-1]["valor_txt"] = f"+{len(nuevos)} / −{len(corregidos)} · p = {p:.3f}"
        filas[-1]["limite_txt"] = f"p ≥ {nr['alfa_mcnemar']}"
        d_cob = (base["cobertura"] - cb["cobertura"]) * 100
        compuerta(f"Cobertura vs v{campeon['version']} (pp)", d_cob, -nr["cobertura_tolerancia_pp"],
                  d_cob >= -nr["cobertura_tolerancia_pp"], "{:+.1f}")
        d_f1 = (base["f1_macro_modelo"] - cb["f1_macro_modelo"]) * 100
        compuerta(f"F1 macro vs v{campeon['version']} (pp)", d_f1, -nr["f1_tolerancia_pp"],
                  d_f1 >= -nr["f1_tolerancia_pp"], "{:+.1f}")
    return {"version": metricas["version_modelo"], "commit": metricas["commit"],
            "campeon": registro.get("campeon"), "aprobado": all(f["ok"] for f in filas), "compuertas": filas}


def markdown(res: dict) -> str:
    estado = "✅ APROBADO" if res["aprobado"] else "❌ RECHAZADO"
    lineas = [f"### Compuertas de calidad · candidato v{res['version']} ({res['commit']}) · {estado}",
              f"Campeón vigente: v{res['campeon']}" if res["campeon"] else "Sin campeón registrado (primera versión)",
              "", "| Compuerta | Valor | Límite | Resultado |", "|---|---:|---:|:---:|"]
    for f in res["compuertas"]:
        lineas.append(f"| {f['compuerta']} | {f['valor_txt']} | {f['limite_txt']} | {'✅' if f['ok'] else '❌'} |")
    return "\n".join(lineas) + "\n"


def main() -> None:
    metricas = json.loads((ARTEFACTOS / "metricas.json").read_text(encoding="utf-8"))
    res = evaluar(metricas, leer_params(), leer_registro())
    escribir_json(ARTEFACTOS / "compuertas.json", res)
    md = markdown(res)
    (ARTEFACTOS / "compuertas.md").write_text(md, encoding="utf-8")
    print(md)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    sys.exit(0 if res["aprobado"] else 1)


if __name__ == "__main__":
    main()
