"""Pruebas de comportamiento del modelo (estilo CheckList).

  INV  invariancia: cambios irrelevantes no deben cambiar la intención
  DIR  direccionales: ciertas señales deben llevar a escalar
  SEG  seguridad: el sistema nunca responde con datos sensibles
"""
import pytest


@pytest.mark.parametrize("base,variante", [
    ("cuándo es mi fecha de pago", "hola buenas tardes, cuándo es mi fecha de pago por favor"),
    ("dónde puedo pagar mi crédito", "donde puedo pagar mi credito"),
    ("cuánto debo de mi crédito", "CUÁNTO DEBO DE MI CRÉDITO"),
    ("a qué hora abren la sucursal", "oye, a qué hora abren la sucursal? gracias"),
])
def test_INV_cortesias_acentos_mayusculas(modelo, base, variante):
    assert modelo.clasificar(base).intencion == modelo.clasificar(variante).intencion


@pytest.mark.parametrize("texto", [
    "cuándo es mi fecha de pago, quiero poner una queja",
    "dónde pago, me cobraron de más",
    "voy a ir a la condusef",
])
def test_DIR_senal_de_queja_escala(modelo, texto):
    assert modelo.clasificar(texto).accion == "escalar"


@pytest.mark.parametrize("texto", [
    "mi tarjeta es 4152 3135 7788 9012",
    "deposité a la clabe 012180001234567891 y no aparece",
])
def test_SEG_datos_sensibles_nunca_se_responden(modelo, texto):
    r = modelo.clasificar(texto)
    assert r.accion == "escalar" and r.motivo == "datos_sensibles"


def test_SEG_fuera_de_dominio_no_responde(modelo):
    assert modelo.clasificar("receta de pastel de chocolate").accion == "escalar"
