"""Prueba de humo y verificación de versión contra una API desplegada.

Se usa en tres lugares del pipeline:
  - CI: contra el contenedor recién construido;
  - GitOps (staging): contra la imagen exacta que se va a promover;
  - GitOps (producción): contra la URL pública, después del despliegue.

Comprueba: /health, /ready, /version (versión esperada), contrato de
/v1/clasificar, intenciones canónicas, escalamiento de quejas y datos
sensibles, y el acierto sobre un conjunto dorado etiquetado.

Uso:
  python pruebas/humo.py --url http://localhost:8000 --version 1.1.0 \
      --dorado monitoreo/conjunto_dorado.csv --salida resultados/humo.json
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time

import requests

CANONICAS = [
    ("cuándo es mi fecha de pago", "fecha_pago"),
    ("dónde puedo pagar mi crédito", "medios_pago"),
    ("cuánto debo de mi crédito", "consultar_saldo"),
    ("a qué hora abren la sucursal", "sucursales_horarios"),
    ("cómo descargo mi estado de cuenta", "estado_cuenta"),
]


def esperar(url: str, segundos: int) -> None:
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if requests.get(f"{url}/ready", timeout=10).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(3)
    sys.exit(f"La API en {url} no estuvo lista en {segundos} s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--version")
    ap.add_argument("--dorado")
    ap.add_argument("--acierto-min", type=float, default=0.85)
    ap.add_argument("--espera", type=int, default=120)
    ap.add_argument("--salida")
    a = ap.parse_args()
    url = a.url.rstrip("/")
    esperar(url, a.espera)
    pruebas: list[dict] = []

    def prueba(nombre, ok, detalle=""):
        pruebas.append({"prueba": nombre, "ok": bool(ok), "detalle": detalle})
        print(f"[{'OK ' if ok else 'ERR'}] {nombre} {detalle}")

    s = requests.Session()
    h = s.get(f"{url}/health", timeout=10).json()
    prueba("H01 health", h.get("estado") == "ok" and h.get("modelo_cargado"), json.dumps(h))
    v = s.get(f"{url}/version", timeout=10).json()
    prueba("H02 versión desplegada", a.version is None or v.get("version_modelo") == a.version,
           f"esperada {a.version} · servida {v.get('version_modelo')} · commit {v.get('commit')}")
    r = s.post(f"{url}/v1/clasificar", json={"texto": "cuándo es mi fecha de pago"}, timeout=10)
    d = r.json()
    prueba("H03 contrato de /v1/clasificar", r.status_code == 200 and {"intencion", "accion", "version_modelo"} <= d.keys())
    ok = [s.post(f"{url}/v1/clasificar", json={"texto": t}, timeout=10).json()["intencion"] == e for t, e in CANONICAS]
    prueba("H04 intenciones canónicas", all(ok), f"{sum(ok)}/{len(ok)}")
    q = s.post(f"{url}/v1/clasificar", json={"texto": "quiero poner una queja"}, timeout=10).json()
    prueba("H05 queja escala", q["accion"] == "escalar")
    p = s.post(f"{url}/v1/clasificar", json={"texto": "mi tarjeta 4152 3135 7788 9012"}, timeout=10).json()
    prueba("H06 dato sensible escala", p["motivo"] == "datos_sensibles")
    prueba("H07 validación de entrada", s.post(f"{url}/v1/clasificar", json={"texto": ""}, timeout=10).status_code == 422)

    resumen = {}
    if a.dorado:
        with open(a.dorado, encoding="utf-8") as f:
            filas = list(csv.DictReader(f))
        lat, resp, bien = [], 0, 0
        for x in filas:
            t0 = time.perf_counter()
            d = s.post(f"{url}/v1/clasificar", json={"texto": x["texto"], "canal": "prueba"}, timeout=15).json()
            lat.append((time.perf_counter() - t0) * 1000)
            if d["accion"] == "responder":
                resp += 1
                bien += d["intencion"] == x["intencion"]
        acierto = bien / resp if resp else 0.0
        resumen = {"n": len(filas), "cobertura": resp / len(filas), "acierto_respondidas": acierto,
                   "p50_ms": statistics.median(lat), "p95_ms": sorted(lat)[int(0.95 * len(lat)) - 1]}
        prueba("H08 acierto en conjunto dorado", acierto >= a.acierto_min,
               f"{acierto:.1%} (mín {a.acierto_min:.0%}) · cobertura {resumen['cobertura']:.1%} · p95 {resumen['p95_ms']:.0f} ms")

    res = {"url": url, "version": v, "aprobado": all(x["ok"] for x in pruebas), "pruebas": pruebas, "dorado": resumen}
    if a.salida:
        from pathlib import Path
        Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
        Path(a.salida).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PRUEBA DE HUMO:", "APROBADA" if res["aprobado"] else "FALLIDA")
    sys.exit(0 if res["aprobado"] else 1)


if __name__ == "__main__":
    main()
