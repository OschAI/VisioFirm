# syntax=docker/dockerfile:1
#
# Platform only -- API, UI, storage. No models:
#   docker build -t visiofirm:platform .
#
# With the model stack (CPU):
#   docker build --target inference -t visiofirm:inference .
#
# With the model stack (CUDA 12.8):
#   docker build --target inference \
#     --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu128 \
#     -t visiofirm:cuda .
#
# The inference image serves either role: its default command runs the web app,
# `visiofirm worker` drains the job queue instead.  See docker-compose.yml.

ARG PYTHON_VERSION=3.12

# ------------------------------------------------------------------ base
FROM python:${PYTHON_VERSION}-slim AS base

# opencv-contrib-python-headless bundles its own FFmpeg and needs no X11, so
# libgl1 and the rest of the GUI stack stay out of the image entirely.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VISIOFIRM_HOST=0.0.0.0 \
    VISIOFIRM_CACHE_DIR=/data

# Projects, weights and the signing key live on the volume, not in the image.
RUN useradd --create-home --uid 10001 visiofirm \
    && mkdir -p /data \
    && chown -R visiofirm:visiofirm /data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/v1/health || exit 1

CMD ["uvicorn", "visiofirm:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

# --------------------------------------------------------- platform build
FROM python:${PYTHON_VERSION}-slim AS build-platform

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# Dependencies install from the metadata alone, against a stub package, so a
# source edit does not re-resolve and re-download every wheel. The stub
# lives in its own directory: setuptools leaves a build/ cache behind, and
# build_py skips any source file older than what is already there -- which
# silently kept the stub's one-line __init__.py in the wheel.
WORKDIR /stub
COPY setup.py README.md MANIFEST.in ./
RUN mkdir -p visiofirm && printf "__version__ = '0'\n" > visiofirm/__init__.py
RUN --mount=type=cache,target=/root/.cache/pip pip install ".[queue,postgres]"

WORKDIR /src
# LICENSE goes into the installed package, as it does from PyPI.
COPY pyproject.toml setup.py README.md MANIFEST.in LICENSE ./
# static/dist is committed, built from static/ts; the image needs no Node.
COPY visiofirm ./visiofirm
# .git stays out of the build context, so setuptools_scm cannot read the tag:
# the release workflow passes it in. A local build reports 0.0.0+unknown.
# ENV, not a per-command variable: build-inference reinstalls the package too.
# Only build stages see it; the runtime stages start from base.
ARG VISIOFIRM_VERSION=0.0.0+unknown
ENV SETUPTOOLS_SCM_PRETEND_VERSION=${VISIOFIRM_VERSION}
RUN pip install --no-deps --force-reinstall --no-cache-dir .

# ------------------------------------------------- platform, pip removed
# A separate stage because build-inference needs pip to keep installing.
FROM build-platform AS strip-platform
RUN pip uninstall -y pip setuptools wheel

# -------------------------------------------------------- inference build
FROM build-platform AS build-inference

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

# Torch is installed from the chosen index first, then frozen into a
# constraints file.  Several dependencies declare a bare `torch` requirement;
# without the constraint pip quietly uninstalls the CPU wheel and pulls the
# CUDA one from PyPI, adding ~2.5 GB to an image meant to be CPU-only.
RUN pip install --no-cache-dir torch torchvision --index-url ${TORCH_INDEX_URL} \
    && pip freeze | grep -iE '^(torch|torchvision|triton|nvidia[-_])' > /etc/pip-torch-constraints.txt

ENV PIP_CONSTRAINT=/etc/pip-torch-constraints.txt \
    PIP_EXTRA_INDEX_URL=${TORCH_INDEX_URL}

# The default model stack is permissively licensed. Add the AGPL Ultralytics
# models with --build-arg EXTRAS=doctr,ultralytics,queue,postgres.
ARG EXTRAS=doctr,queue,postgres
# docTR and ultralytics declare a hard `opencv-python` requirement, which
# unpacks into the same cv2/ directory as the contrib build and removes the
# trackers -- and links against a GUI stack this image deliberately omits.
# Install order is load-bearing: remove opencv-python first, then reinstall the
# contrib build, since uninstalling it afterwards deletes the shared cv2 files.
# tests/test_opencv_build.py asserts the result.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-cache-dir ".[${EXTRAS}]" \
    && pip uninstall -y opencv-python \
    && pip install --force-reinstall --no-deps "opencv-contrib-python-headless>=5.1" \
    && pip uninstall -y pip setuptools wheel

# ------------------------------------------------------ inference runtime
FROM base AS inference
COPY --from=build-inference /opt/venv /opt/venv
USER visiofirm

# ------------------------------------------------------- platform runtime
# Last: it is what `docker build .` gives, without a target.
FROM base AS platform
COPY --from=strip-platform /opt/venv /opt/venv
USER visiofirm
