"""Fixtures comunes. Las pruebas de API y de comportamiento usan el artefacto
recién entrenado en artefactos/ (CI corre `pipeline.entrenar` antes de pytest)."""
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
MODELO = RAIZ / "artefactos" / "cenzi_model.joblib"

requiere_modelo = pytest.mark.skipif(not MODELO.exists(), reason="ejecuta primero: python -m pipeline.entrenar")


@pytest.fixture(scope="session")
def cliente():
    if not MODELO.exists():
        pytest.skip("sin artefacto entrenado")
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def clasificar(cliente):
    def _f(texto, **extra):
        return cliente.post("/v1/clasificar", json={"texto": texto, **extra})
    return _f


@pytest.fixture(scope="session")
def modelo():
    if not MODELO.exists():
        pytest.skip("sin artefacto entrenado")
    from app.modelo import ClasificadorCenzi
    return ClasificadorCenzi(MODELO)
