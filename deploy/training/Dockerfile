# =============================================================================
# FILE: deploy/training/Dockerfile
# What trains a model on this computer (#945): Python, and the libraries in
# requirements.txt. `nettrades train install` builds it here, on the computer that
# trains. So NVIDIA's own libraries come straight from NVIDIA's packages to whoever
# uses them, and NETTRADES doesn't hand them on.
# The programs themselves (train_adapter.py, finish.py) aren't in it: scripts/train.py
# mounts them, so an update of NETTRADES doesn't need a new image for them.
# =============================================================================
FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# The programs of llama.cpp, which make the model file, need this library.
RUN mkdir /nettrades-training && apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Only these versions, only ready-made packages, and each with its checksum.
# The folder's name stands in the name of each step. scripts/train.py finds them by
# it when it empties Docker's build cache, which would keep 10 GB otherwise.
COPY requirements.txt /nettrades-training/
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary=:all: -r /nettrades-training/requirements.txt

# No image without licences that were looked at.
COPY licences.py /nettrades-training/
RUN python /nettrades-training/licences.py

USER 65534
