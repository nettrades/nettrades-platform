# =============================================================================
# FILE: deploy/docker/nettrades-ui/asr_service/Dockerfile
# =============================================================================
# Thin proxy that forwards audio to an existing llama-server running the
# Audar-ASR-V1-Flash model. Includes ffmpeg so the proxy can transcode the
# browser's webm/opus output to 16 kHz mono PCM WAV, which is what
# llama.cpp's mtmd audio decoder accepts.
# =============================================================================
FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# The ASR service is a thin transcription proxy. It does not manage
# containers, so it does not need the Docker CLI. The previous version
# installed docker.io and docker-compose-plugin (copy-pasted from the
# nettrades-ui Dockerfile) — docker-compose-plugin does not exist in
# Debian trixie's repos, and the packages were never used at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends \
 ffmpeg \
    bash \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
EXPOSE 9000

HEALTHCHECK --interval=30s --timeout=5s \
  CMD curl -f http://localhost:9000/health || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9000"]