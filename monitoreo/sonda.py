"""Sonda de monitoreo de producción (la ejecuta el workflow «Monitoreo» cada día).

1. Consulta /version y /metrics de la API desplegada.
2. Envía el conjunto dorado etiquetado y mide disponibilidad, latencia, cobertura
   y acierto (calidad observable desde fuera, sin datos reales de clientes).
3. Calcula el PSI de la distribución de confianza del tráfico (histograma de
   /metrics) contra la referencia guardada en el registro para esa versión.
4. Evalúa las reglas de monitoreo/alertas.yaml y escribe el reporte.
   Si hay alertas, el workflow abre un issue con la etiqueta «alerta-modelo».

Uso:  python -m monitoreo.sonda --url https://cenzi-mlops-api.onrender.com --salida resultados/
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from monitoreo.metricas import RAIZ, evaluar_alertas, leer_alertas, psi, wilson_superior


def histograma_confianza(texto_metrics: str) -> tuple[list[float], list[float], int]:
    cub = [(float(m.group(1)), int(m.group(2))) for m in
           re.finditer(r'cenzi_confianza_bucket\{le="([0-9.]+)"\} (\d+)', texto_metrics)]
    total = int(re.search(r"cenzi_confianza_count (\d+)", texto_metrics).group(1))
    acumulados = [n for _, n in cub]
    por_cubeta = [acumulados[0]] + [b - a for a, b in zip(acumulados[:-1], acumulados[1:], strict=True)]
    return [c for c, _ in cub], [n / total if total else 0.0 for n in por_cubeta], total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--salida", default="resultados")
    a = ap.parse_args()
    url = a.url.rstrip("/")
    s = requests.Session()
    inicio = time.time()
    while time.time() - inicio < 180:          # el plan gratuito de Render se suspende sin tráfico
        try:
            if s.get(f"{url}/ready", timeout=30).status_code == 200:
                break
        except requests.RequestException:
            time.sleep(5)
    arranque_s = time.time() - inicio
    version = s.get(f"{url}/version", timeout=30).json()

    filas = list(csv.DictReader(open(RAIZ / "monitoreo" / "conjunto_dorado.csv", encoding="utf-8")))
    ok, lat, resp, bien = 0, [], 0, 0
    for x in filas:
        t0 = time.perf_counter()
        try:
            r = s.post(f"{url}/v1/clasificar", json={"texto": x["texto"], "canal": "prueba"}, timeout=30)
            lat.append((time.perf_counter() - t0) * 1000)
            if r.status_code < 500:
                ok += 1
                d = r.json()
                if d["accion"] == "responder":
                    resp += 1
                    bien += d["intencion"] == x["intencion"]
        except requests.RequestException:
            pass

    cubetas, actual, n_trafico = histograma_confianza(s.get(f"{url}/metrics", timeout=30).text)
    registro = json.loads((RAIZ / "modelos" / "registro.json").read_text(encoding="utf-8"))
    ref = next((v.get("referencia_confianza") for v in registro["versiones"]
                if v["version"] == version.get("version_modelo")), None)
    valor_psi = psi(ref["proporciones"], actual) if ref and n_trafico >= 200 else float("nan")

    valores = {"disponibilidad_1h": ok / len(filas), "p95_ms_1h": sorted(lat)[int(0.95 * len(lat)) - 1] if lat else None,
               "acierto_auditoria_6h": bien / resp if resp else 0.0,
               "acierto_auditoria_6h_wsup": wilson_superior(bien, resp), "cobertura_6h": resp / len(filas),
               "psi_confianza_6h": valor_psi}
    cfg = leer_alertas()
    alertas = evaluar_alertas(valores, cfg["alertas"], cfg.get("inhibiciones"))
    reporte = {"utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "url": url, "version": version,
               "arranque_s": round(arranque_s, 1), "n_trafico_desde_arranque": n_trafico,
               "p50_ms": statistics.median(lat) if lat else None, "valores": valores, "alertas": alertas}

    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    (out / "monitoreo.json").write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [f"### Monitoreo de producción · v{version.get('version_modelo')} · {reporte['utc']}",
          f"Arranque (cold start): {arranque_s:.1f} s · tráfico desde el arranque: {n_trafico} consultas", "",
          "| Métrica | Valor |", "|---|---:|"]
    for k, v in valores.items():
        md.append(f"| {k} | {'—' if v is None or v != v else (f'{v:.3f}' if isinstance(v, float) else v)} |")
    md += ["", f"**Alertas disparadas: {len(alertas)}**"] + [f"- {x['id']} ({x['severidad']}): {x['descripcion']} "
                                                             f"→ {x['runbook']}" for x in alertas]
    texto = "\n".join(md) + "\n"
    (out / "monitoreo.md").write_text(texto, encoding="utf-8")
    print(texto)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(texto)
    if os.getenv("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"alertas={len(alertas)}\n")


if __name__ == "__main__":
    main()
