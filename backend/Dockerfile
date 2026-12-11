# Build from the repository root so the runtime contains both the single-port
# web proxy/static assets and the committed local-vision weights:
#   docker build -f backend/Dockerfile .
#
# Domestic-cloud users can override PYTHON_IMAGE (for a registry mirror) and
# PIP_INDEX_URL without changing this file.
ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_EXTRA_INDEX_URL=
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    PIP_EXTRA_INDEX_URL=${PIP_EXTRA_INDEX_URL}

WORKDIR /app

# requirements-vision.txt includes the API requirements and adds the local
# Torch/vision runtime needed for PETMIND_ANALYSIS_PROVIDER=auto to select the
# committed pain-v3 models at runtime.
COPY backend/requirements.txt backend/requirements-vision.txt /tmp/requirements/
RUN python -m pip install --upgrade pip \
    && python -m pip install --no-cache-dir -r /tmp/requirements/requirements-vision.txt

COPY backend/petmind /app/backend/petmind
COPY backend/migrations /app/backend/migrations
COPY backend/alembic.ini /app/backend/alembic.ini
COPY scripts/serve_web.py /app/scripts/serve_web.py

# Keep the full currently shipped UI in the image; no production bind mounts
# means a cloud restart cannot silently omit ui-kit/design tokens/assets.
COPY index.html style.css design-tokens.css ui-kit.js app.js api-client.js face-box.js /app/
COPY assets /app/assets

# LocalVisionProvider resolves this path relative to /app/backend/petmind/ai.
# Copy all three required families, including pain-v3's manifest and ensemble.
COPY research/coco-v1/weights /app/research/coco-v1/weights

WORKDIR /app/backend
EXPOSE 5173 8000
CMD ["uvicorn", "petmind.main:app", "--host", "127.0.0.1", "--port", "8000"]
