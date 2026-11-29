"""Genera los datos del cambio de producto de noviembre de 2026 (drift).

Contexto del caso: Financiera Cenzontle lanzó «Cenzi Plus» (línea de crédito
revolvente) y el cobro con CoDi/DiMo y código QR. Los clientes empezaron a
preguntar con vocabulario que el modelo nunca vio. El equipo de atención
etiquetó las consultas que Cenzi escaló durante la semana y con ellas se armó
un lote de entrenamiento. Este script produce, con frases base DISTINTAS:

  data/lotes/2026-11_productos_nuevos.csv   lote etiquetado para reentrenar (v1.2.0)
  operacion/trafico_productos_nuevos.csv    tráfico nuevo que sólo usa la simulación
                                            de operación (nunca se entrena con él)

También incluye nuevas formas de expresar quejas y aclaraciones que no tenían
palabra clave y que el modelo respondía por error.

Uso:  python -m operacion.generar_lote_productos
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

from pipeline.generar_dataset import CAMPOS, variante

RAIZ = Path(__file__).resolve().parents[1]
ACCION = {"aclaracion": "escalar", "queja": "escalar"}

LOTE = {
    "consultar_saldo": ["cuál es el pago mínimo de Cenzi Plus", "cuánto tengo de línea disponible",
                        "límite de crédito de mi línea revolvente", "cuánto llevo dispuesto de Cenzi Plus"],
    "fecha_pago": ["fecha de corte de Cenzi Plus", "cuándo corta mi línea revolvente", "día límite del pago mínimo",
                   # contraste agregado tras el análisis de errores de la v1.2.0-rc1 («límite» ≠ límite de crédito)
                   "cuál es la fecha límite para pagar Cenzi Plus", "hasta qué día tengo de límite para pagar la línea"],
    "medios_pago": ["puedo pagar con CoDi", "cómo pago con código QR", "pagar con DiMo desde mi celular",
                    "domiciliar el pago de Cenzi Plus"],
    "pago_no_reflejado": ["pagué con CoDi y no se refleja", "el QR dice exitoso pero no se abonó",
                          "mandé el abono por DiMo y no se aplica"],
    "requisitos_credito": ["requisitos para Cenzi Plus", "cómo pido un aumento de línea",
                           "quién puede tener la línea revolvente"],
    "tasa_cat": ["qué tasa tiene Cenzi Plus", "cobran anualidad en la línea revolvente",
                 "comisión por disposición en efectivo"],
    "estado_cuenta": ["movimientos de mi línea revolvente", "comprobante del pago con CoDi"],
    "actualizar_datos": ["vincular mi celular a CoDi", "cambiar el número asociado a DiMo"],
    "estatus_solicitud": ["en qué va mi aumento de línea", "ya activaron mi Cenzi Plus"],
    "reestructura": ["puedo pasar mi saldo de Cenzi Plus a pagos fijos", "no alcanzo a cubrir el pago mínimo"],
    "aclaracion": ["aparece un pago con CoDi que no hice", "me descontaron un QR que yo no autoricé",
                   "hay una disposición de mi Cenzi Plus que no fue mía", "el cobro de la anualidad no me corresponde",
                   "me llegó un cargo de una tienda que no conozco", "el monto del estado de cuenta no cuadra"],
    "queja": ["llevo una semana esperando y nadie me resuelve", "el asesor me colgó",
              "me tratan como si no fuera cliente", "ya me cansé de dar vueltas a la sucursal",
              "nadie me explica nada y me siguen cobrando", "me prometieron una llamada y nunca llegó"],
}

TRAFICO = {
    "consultar_saldo": ["de cuánto es mi límite en la línea", "cuánto puedo disponer todavía",
                        "pago para no generar intereses en Cenzi Plus"],
    "fecha_pago": ["qué día es el corte de la línea", "hasta cuándo cubro el mínimo"],
    "medios_pago": ["se puede domiciliar Cenzi Plus a mi nómina", "acepta CoDi la app", "dónde está el QR para abonar"],
    "pago_no_reflejado": ["el cobro por QR salió exitoso y la línea no se libera", "abono por DiMo sin aplicar"],
    "requisitos_credito": ["me pueden subir el límite", "qué necesito para la línea revolvente"],
    "tasa_cat": ["cuánto cobran por sacar efectivo de la línea", "tiene anualidad Cenzi Plus"],
    "estado_cuenta": ["detalle de disposiciones de la línea", "constancia de mi pago con CoDi"],
    "actualizar_datos": ["dar de alta otro celular en DiMo"],
    "estatus_solicitud": ["ya quedó mi incremento de línea"],
    "reestructura": ["quiero convertir lo que debo de la línea en mensualidades"],
    "aclaracion": ["salió una disposición que yo no hice", "el QR me cobró dos veces el mismo pago"],
    "queja": ["nadie me da solución desde hace días", "me dejaron esperando una hora en la línea"],
}


def generar(frases: dict[str, list[str]], prefijo: str, semilla: int, variantes: int) -> list[dict]:
    rng = random.Random(semilla)
    filas = []
    for intencion, lista in frases.items():
        for j, frase in enumerate(lista):
            grupo = f"{prefijo}-{intencion}-{j:02d}"
            vistos = {frase}
            filas.append({"texto": frase, "intencion": intencion, "accion": ACCION.get(intencion, "responder"),
                          "frase_base": grupo, "estilo": "original"})
            intentos = 0
            while len(vistos) < variantes + 1 and intentos < 200:
                intentos += 1
                v, estilo = variante(frase, rng)
                if v not in vistos:
                    vistos.add(v)
                    filas.append({"texto": v, "intencion": intencion, "accion": ACCION.get(intencion, "responder"),
                                  "frase_base": grupo, "estilo": estilo})
    rng.shuffle(filas)
    for k, f in enumerate(filas, start=1):
        f["id"] = f"{prefijo.upper()}{k:04d}"
    return filas


def escribir(ruta: Path, filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)
    print(f"{len(filas)} filas -> {ruta.relative_to(RAIZ)}")


def main() -> None:
    escribir(RAIZ / "data" / "lotes" / "2026-11_productos_nuevos.csv", generar(LOTE, "l2611", 2611, 5))
    escribir(RAIZ / "operacion" / "trafico_productos_nuevos.csv", generar(TRAFICO, "t2611", 1126, 5))


if __name__ == "__main__":
    main()
