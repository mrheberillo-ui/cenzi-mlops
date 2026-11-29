# ---------------------------------------------------------------------------
# Cenzi API · imagen de producción
# El modelo NO se entrena aquí: se copia el artefacto ya aprobado por las
# compuertas de calidad (artefactos/cenzi_model.joblib), de modo que la imagen
# es inmutable y trazable a una versión del registro de modelos.
# ---------------------------------------------------------------------------
ARG BASE_IMAGE=python:3.13-slim
FROM ${BASE_IMAGE}
ARG CENZI_VERSION=dev
ARG CENZI_COMMIT=local
LABEL org.opencontainers.image.title="cenzi-mlops-api" \
      org.opencontainers.image.source="https://github.com/mrheberillo-ui/cenzi-mlops" \
      org.opencontainers.image.description="API del clasificador de consultas Cenzi (MSCA2102)" \
      org.opencontainers.image.version="${CENZI_VERSION}" \
      org.opencontainers.image.revision="${CENZI_COMMIT}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000 CENZI_MODEL_PATH=/app/artefactos/cenzi_model.joblib CENZI_ENV=contenedor \
    CENZI_VERSION=${CENZI_VERSION} CENZI_COMMIT=${CENZI_COMMIT}
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --root-user-action=ignore -r requirements.txt
COPY app/ app/
COPY artefactos/cenzi_model.joblib artefactos/
RUN useradd --system --uid 10001 --no-create-home cenzi
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/ready', timeout=2)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY:-1} --no-access-log"]
