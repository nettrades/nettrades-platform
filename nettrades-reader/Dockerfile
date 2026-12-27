# =============================================================================
# FILE: nettrades-reader/Dockerfile
# The document reader (#281). Small on purpose: it opens files that anybody may
# have made, so there is nothing in it but Python and what reads them.
#   docker compose build document-reader
# =============================================================================
FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY reader/ ./reader/

USER 65534
EXPOSE 8080
CMD ["uvicorn", "reader.app:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log", "--no-server-header"]
