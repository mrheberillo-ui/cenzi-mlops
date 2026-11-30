"""Gráficas y tablas de la semana de operación simulada (lee operacion/salida/)."""
from __future__ import annotations

import csv
import json
import math
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

from monitoreo.metricas import GestorAlertas, leer_alertas  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
ENT = RAIZ / "operacion" / "salida"
SAL = RAIZ / "docs" / "operacion"
AZUL, NARANJA, AQUA, TINTA, GRIS = "#257de0", "#f47230", "#00b894", "#1f2328", "#8c959f"
CAIDA, LANZ, PROM = datetime(2026, 11, 25, 15, 20), datetime(2026, 11, 26, 10), datetime(2026, 11, 28, 12)
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": GRIS, "axes.labelcolor": TINTA,
                     "xtick.color": TINTA, "ytick.color": TINTA, "axes.grid": True, "grid.color": "#e6e8eb",
                     "grid.linewidth": 0.6})


def num(x):
    try:
        v = float(x)
        return v if not math.isnan(v) else None
    except (TypeError, ValueError):
        return None


def eventos(ax, texto=True):
    for t, et in ((CAIDA, "caída"), (LANZ, "lanzamiento Cenzi Plus"), (PROM, "v1.2.0 en producción")):
        ax.axvline(t, color=GRIS, lw=1, ls="--")
        if texto:
            ax.text(t, ax.get_ylim()[1], " " + et, fontsize=7.5, color=TINTA, va="top", ha="left")


def eje_x(ax):
    ax.xaxis.set_major_locator(mdates.DayLocator())
    dias = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
    ax.xaxis.set_major_formatter(plt.FuncFormatter(
        lambda x, _: f"{dias[mdates.num2date(x).weekday()]} {mdates.num2date(x).day}"))


def main() -> None:
    SAL.mkdir(parents=True, exist_ok=True)
    v = list(csv.DictReader((ENT / "ventanas_5min.csv").open(encoding="utf-8")))
    t = [datetime.fromisoformat(x["inicio"]) for x in v]

    # F1 volumen por hora y errores
    sol, err = {}, {}
    for x, ti in zip(v, t, strict=True):
        h = ti.replace(minute=0)
        sol[h] = sol.get(h, 0) + int(x["solicitudes"])
        err[h] = err.get(h, 0) + int(x["errores"])
    hs = sorted(sol)
    fig, ax = plt.subplots(2, 1, figsize=(9, 4.6), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    ax[0].bar(hs, [sol[h] for h in hs], width=0.036, color=AZUL)
    ax[0].set_ylabel("solicitudes por hora")
    eventos(ax[0])
    ax[1].bar(hs, [err[h] for h in hs], width=0.036, color=NARANJA)
    ax[1].set_ylabel("errores")
    eventos(ax[1], texto=False)
    eje_x(ax[1])
    fig.suptitle("Volumen atendido y errores por hora · 23 al 29 de noviembre de 2026", x=0.01, ha="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(SAL / "fig_volumen_errores.png", dpi=200)
    plt.close(fig)

    # F2 cobertura 6 h + porcentaje de tráfico de producto nuevo
    fig, ax = plt.subplots(2, 1, figsize=(9, 4.8), sharex=True)
    cob = [num(x["cobertura_6h"]) for x in v]
    ax[0].plot(t, [c * 100 if c is not None else None for c in cob], color=AZUL, lw=2)
    ax[0].axhline(50, color=TINTA, lw=1)
    ax[0].text(t[0], 50.6, "meta de contención 50 %", fontsize=7.5, color=TINTA)
    ax[0].set_ylabel("cobertura 6 h (%)")
    ax[0].set_ylim(40, 66)
    eventos(ax[0])
    pct = []
    for i in range(len(v)):
        ventana = v[max(0, i - 11): i + 1]
        s = sum(int(x["solicitudes"]) for x in ventana)
        pct.append(100 * sum(int(x["producto_nuevo"]) for x in ventana) / s if s else None)
    ax[1].plot(t, pct, color=NARANJA, lw=2)
    ax[1].set_ylabel("consultas de\nproducto nuevo (%)")
    eventos(ax[1], texto=False)
    eje_x(ax[1])
    fig.suptitle("Cobertura y mezcla de tráfico (ventanas móviles)", x=0.01, ha="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(SAL / "fig_cobertura_drift.png", dpi=200)
    plt.close(fig)

    # F3 términos emergentes y PSI
    fig, ax = plt.subplots(2, 1, figsize=(9, 4.6), sharex=True)
    ax[0].step(t, [num(x["terminos_emergentes_6h"]) or 0 for x in v], where="post", color=AZUL, lw=2)
    ax[0].axhline(3, color=TINTA, lw=1)
    ax[0].text(t[0], 3.2, "umbral AL-DRF-02 (3 términos)", fontsize=7.5, color=TINTA)
    ax[0].set_ylabel("términos emergentes")
    eventos(ax[0])
    ax[1].plot(t, [num(x["psi_confianza_6h"]) for x in v], color=AQUA, lw=2)
    ax[1].axhline(0.20, color=TINTA, lw=1)
    ax[1].text(t[0], 0.205, "umbral AL-DRF-01 (PSI 0.20)", fontsize=7.5, color=TINTA)
    ax[1].set_ylabel("PSI de la confianza")
    eventos(ax[1], texto=False)
    eje_x(ax[1])
    fig.suptitle("Señales de drift: vocabulario emergente frente a PSI", x=0.01, ha="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(SAL / "fig_senales_drift.png", dpi=200)
    plt.close(fig)

    # Alertas ingenuas (sin persistencia, sin enfriamiento, sin inhibición, acierto puntual) vs inteligentes
    cfg = leer_alertas()
    ingenuas = [dict(r, para_min=0, enfriamiento_min=0) for r in cfg["alertas"]]
    for r in ingenuas:
        if r["id"] == "AL-CAL-01":
            r["metrica"] = "acierto_auditoria_6h"
    g = GestorAlertas(ingenuas, [])
    for x, ti in zip(v, t, strict=True):
        g.evaluar(ti, {k: num(x.get(k)) for k in ("disponibilidad_1h", "p95_ms_1h", "acierto_auditoria_6h",
                                                  "psi_confianza_6h", "terminos_emergentes_6h", "cobertura_6h")})
    n_ing = len(g.historial) + len(g.activas)
    from collections import Counter
    por_id = Counter(a["id"] for a in g.historial + list(g.activas.values()))
    intel = json.loads((ENT / "resumen.json").read_text(encoding="utf-8"))["alertas"]
    comp = {"ingenuas": n_ing, "ingenuas_por_id": dict(por_id), "inteligentes": intel["notificaciones"],
            "inteligentes_por_id": intel["por_id"]}
    (SAL / "comparacion_alertas.json").write_text(json.dumps(comp, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(comp, ensure_ascii=False))

    ids = sorted(set(por_id) | set(intel["por_id"]))
    fig, ax = plt.subplots(figsize=(7.5, 3.2))
    y = range(len(ids))
    ax.barh([i + 0.2 for i in y], [por_id.get(i, 0) for i in ids], height=0.38, color=NARANJA, label="reglas ingenuas")
    ax.barh([i - 0.2 for i in y], [intel["por_id"].get(i, 0) for i in ids], height=0.38, color=AZUL,
            label="persistencia + enfriamiento + inhibición + Wilson")
    for i, a in enumerate(ids):
        ax.text(por_id.get(a, 0) + 0.3, i + 0.2, str(por_id.get(a, 0)), va="center", fontsize=8, color=TINTA)
        ax.text(intel["por_id"].get(a, 0) + 0.3, i - 0.2, str(intel["por_id"].get(a, 0)), va="center", fontsize=8,
                color=TINTA)
    ax.set_yticks(list(y), ids)
    ax.set_xlabel("notificaciones en la semana")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=2, fontsize=8)
    ax.set_title(f"Notificaciones de alerta: {n_ing} ingenuas frente a {intel['notificaciones']} inteligentes",
                 loc="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(SAL / "fig_alertas.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
