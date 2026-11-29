"""Pruebas unitarias de las reglas de negocio (sin modelo)."""
from app import reglas


def test_R01_enmascarar():
    t = reglas.enmascarar("tarjeta 4152 3135 7788 9012 curp GOML850101HQTRRS09")
    assert "4152" not in t and "GOML" not in t and "[TARJETA]" in t and "[CURP]" in t


def test_R02_normalizar():
    assert reglas.normalizar("  ÁRBOL   Pequeño ") == "arbol pequeno"


def test_R03_letras_suficientes():
    assert not reglas.letras_suficientes("123 !!")
    assert reglas.letras_suficientes("pago")


def test_R04_enmascarar_conserva_el_texto_alrededor():
    assert reglas.enmascarar("mi tarjeta es 4152 3135 7788 9012 y no pasa") == "mi tarjeta es [TARJETA] y no pasa"
    assert reglas.enmascarar("tarjeta 4152-3135-7788-9012.") == "tarjeta [TARJETA]."


def test_R05_palabras_de_escalamiento():
    assert reglas.palabra_de_escalamiento("quiero poner una QUEJA")
    assert reglas.palabra_de_escalamiento("me cobraron de más")
    assert reglas.palabra_de_escalamiento("cuándo es mi fecha de pago") is None


def test_R06_clabe_y_curp_detectadas():
    assert reglas.contiene_datos_sensibles("mi clabe 012180001234567891")
    assert reglas.contiene_datos_sensibles("curp GOML850101HQTRRS09")
    assert not reglas.contiene_datos_sensibles("mi contrato 12345")


def test_R07_sin_falsos_escalamientos_por_subcadena():
    """Hallazgo de equidad v1.0.0: la búsqueda por subcadena escalaba consultas benignas."""
    for benigna in ("disculpe la molestia, cuándo pago", "cuánto es el enganche", "perdón por la molestia"):
        assert reglas.palabra_de_escalamiento(benigna) is None, benigna


def test_R08_sigue_escalando_lo_negativo():
    for negativa in ("me molesta que no contesten", "me engañaron con la tasa", "fue un robo", "estoy harta"):
        assert reglas.palabra_de_escalamiento(negativa), negativa
