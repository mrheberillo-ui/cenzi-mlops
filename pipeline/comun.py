"""Utilidades compartidas por las etapas del pipeline."""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
ARTEFACTOS = RAIZ / "artefactos"
REGISTRO = RAIZ / "modelos" / "registro.json"


def leer_params(ruta: Path | None = None) -> dict:
    return yaml.safe_load((ruta or RAIZ / "params.yaml").read_text(encoding="utf-8"))


def leer_csv(ruta: Path) -> list[dict[str, str]]:
    with Path(ruta).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def escribir_json(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def sha256(ruta: Path) -> str:
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def commit_actual() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=RAIZ, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "sin-git"


def leer_registro() -> dict:
    if REGISTRO.exists():
        return json.loads(REGISTRO.read_text(encoding="utf-8"))
    return {"campeon": None, "versiones": []}
