from setuptools import find_packages, setup

# Serving annotations and running models are separate jobs with wildly
# different footprints, so they are separate installs:
#
#   pip install visiofirm               platform + UI + API
#   pip install 'visiofirm[inference]'  adds the model stack
#   pip install 'visiofirm[scenes]'     adds 3D point cloud and mesh import
#   pip install 'visiofirm[all]'        everything
PLATFORM_REQUIRES = [
    "fastapi>=0.165.0",
    "uvicorn>=0.55.0",
    "pydantic>=2.14",
    "pydantic-settings>=2.0.0",
    # A TypedDict that pydantic takes on Python 3.11 too.
    "typing-extensions>=4.12",
    "python-dotenv>=1.0",
    # One schema definition, two dialects: SQLite by default, PostgreSQL when a
    # deployment outgrows a single file.  Alembic carries the upgrade path.
    "SQLAlchemy>=2.0.36",
    "alembic>=1.14",
    "PyJWT>=2.10.0",
    # Account security: argon2id password hashes (bcrypt still verifies the
    # hashes earlier versions stored, until each is upgraded at sign-in),
    # authenticator-app codes and their QR code, and passkeys.
    "argon2-cffi>=25.1",
    "bcrypt>=4.2.0",
    "pyotp>=2.9",
    "segno>=1.6",
    "webauthn>=2.5",
    "python-multipart>=0.0.20",
    "Werkzeug>=3.1.3",
    "Jinja2>=3.1.4",
    "Pillow>=11.0.0",
    "numpy>=1.26",
    # contrib for the legacy trackers, headless because VisioFirm never opens a
    # window.  docTR and ultralytics declare a hard `opencv-python` requirement and
    # RapidOCR `opencv-python-headless`, so [doctr], [ultralytics], [ocr] and [all] unpack another
    # build into the same `cv2` package; the Dockerfile and CI reinstall contrib last to
    # undo that, and `visiofirm doctor` gives everybody else the command.
    "opencv-contrib-python-headless>=5.1",
    "PyYAML>=6.0.2",
    "filelock>=3.16",
    "psutil>=7.0.0",
    "rarfile>=4.2",
    "rapidfuzz>=3.13.0",
    # Matching several people's annotations of one image, object to object.
    "scipy>=1.11",
    # Licence signatures (Ed25519) and encrypted LLM keys at rest.
    "cryptography>=42",
    # The Python SDK, and the agent chat's calls to OpenAI-compatible endpoints.
    "httpx>=0.27",
    "tqdm>=4.67.1",
]

INFERENCE_REQUIRES = [
    "torch>=2.15.0",
    "torchvision>=0.29.2",
    # SAM 2.1 (clicks, masks, video tracking), Grounding DINO, RT-DETRv2, CLIP.
    "transformers>=5.26.0",
    "networkx>=3.4.2",
    # The vendored MoGe-2 depth backend (scipy, a base requirement, solves for
    # the focal length and shift); huggingface-hub fetches the checkpoint.  See
    # visiofirm/inference/moge/VENDOR.md for why it is vendored rather than
    # installed -- MoGe is not on PyPI and pulls a CUDA extension.
    "huggingface-hub>=0.26",
]

# OCR: local, permissively licensed recognition. RapidOCR runs PP-OCRv5 ONNX
# models through onnxruntime (Apache-2.0 code and models); Tesseract is used
# when its system binary is on PATH. EasyOCR and Surya are not shipped.
# RapidOCR leaves python-bidi out and fails without it on Arabic.
OCR_REQUIRES = ["rapidocr>=3", "onnxruntime>=1.20", "python-bidi>=0.4.2"]

# The second OCR engine, for documents. An extra of its own, not part of [all]: it requires
# `opencv-python`, with which VisioFirm does not start on a Linux without a desktop.
DOCTR_REQUIRES = ["python-doctr>=0.9"]

# Optional and AGPL-3.0: the YOLO detectors and YOLO26 depth heads. Kept out
# of [inference] and [all] so the default model stack stays permissively
# licensed; check its terms before shipping it in a closed product.
ULTRALYTICS_REQUIRES = ["ultralytics>=8.4.227"]

# 3D Scene projects: one reader per family of formats, each the library made
# for it; the one-click box's k-d tree, graph and rotations use scipy, which
# every install has. No torch: a server can annotate point clouds without the
# model stack.
SCENES_REQUIRES = [
    "trimesh>=4.5",  # PLY, OBJ, glTF/GLB, STL
    "laspy[lazrs]>=2.5",  # LAS, and LAZ through the lazrs decompressor
    "pypcd4>=1.1",  # PCD: ASCII, binary and LZF-compressed
]

PLOTS_REQUIRES = ["matplotlib>=3.8.0"]

# Only needed to spread jobs across processes; the default in-process backend
# needs nothing extra.
QUEUE_REQUIRES = ["redis>=5.0"]

# PostgreSQL is opt-in: the default single-file SQLite install needs no driver.
POSTGRES_REQUIRES = ["psycopg[binary]>=3.2"]

# Optional error and trace exporters, off unless configured: Sentry with
# VISIOFIRM_SENTRY_DSN, OpenTelemetry with OTEL_EXPORTER_OTLP_ENDPOINT.
SENTRY_REQUIRES = ["sentry-sdk>=2.0"]
OTEL_REQUIRES = [
    "opentelemetry-sdk>=1.27",
    "opentelemetry-exporter-otlp-proto-http>=1.27",
    "opentelemetry-instrumentation-fastapi>=0.48b0",
    "opentelemetry-instrumentation-sqlalchemy>=0.48b0",
    "opentelemetry-instrumentation-httpx>=0.48b0",
]

# The unified VISIOFIRM_PARQUET export: every task of every item as one table.
PARQUET_REQUIRES = ["pyarrow>=17"]

# Building the documentation site; the sources read fine as Markdown without it.
DOCS_REQUIRES = ["mkdocs>=1.6", "mkdocs-material>=9.5"]

# What CI runs; `pip install -e '.[dev]'` reproduces it.
DEV_REQUIRES = [
    "pytest>=9.0",
    "pytest-cov>=5.0",
    "pytest-xdist>=3.6",
    "httpx>=0.27",
    "ruff>=0.17.8",
    # The guards: types, one-way imports, dead code. See docs/contributing.md.
    "mypy>=2.5.0",
    "scipy-stubs>=1.16",
    "types-PyYAML>=6.0.12.20261223",
    "types-tqdm>=4.67",
    "import-linter>=2.18",
    "vulture>=2.16",
    "pre-commit>=4.0",
] + DOCS_REQUIRES


with open("README.md", encoding="utf-8") as f:
    long_description = f.read()

setup(
    name="visiofirm",
    # No version here: setuptools_scm derives it from the git tag. See
    # [tool.setuptools_scm] in pyproject.toml.
    author="Safouane El Ghazouali",
    author_email="safouane.elghazouali@gmail.com",
    description="Fast almost fully automated image annotation tool for computer vision tasks detection, oriented bounding boxes and segmentation.",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/OschAI/VisioFirm",
    packages=find_packages(),
    include_package_data=True,
    # Alembic looks these up on disk at runtime; they are not imported, so
    # find_packages() would not carry them into the wheel on its own.
    package_data={
        "visiofirm": [
            # Tells type checkers that the types here are meant for them.
            "py.typed",
            "db/migrations/*.py",
            "db/migrations/*.mako",
            "db/migrations/versions/*.py",
            # Apache 2.0 requires the notice to travel with
            # the vendored DINOv2 and MoGe code.
            "inference/moge/VENDOR.md",
            "inference/moge/vendor/LICENSE",
        ]
    },
    # Platform: the API, the UI and storage.  No torch -- roughly 300 MB of
    # dependencies (500 MB on Linux) rather than 1.6 GB and more with CUDA, so a server that only serves annotation
    # work does not carry a machine-learning stack it never calls.
    install_requires=PLATFORM_REQUIRES,
    extras_require={
        "inference": INFERENCE_REQUIRES,
        "ocr": OCR_REQUIRES,
        "doctr": INFERENCE_REQUIRES + DOCTR_REQUIRES,
        "ultralytics": INFERENCE_REQUIRES + ULTRALYTICS_REQUIRES,
        "scenes": SCENES_REQUIRES,
        "plots": PLOTS_REQUIRES,
        "queue": QUEUE_REQUIRES,
        "postgres": POSTGRES_REQUIRES,
        "sentry": SENTRY_REQUIRES,
        "otel": OTEL_REQUIRES,
        "parquet": PARQUET_REQUIRES,
        "docs": DOCS_REQUIRES,
        "dev": DEV_REQUIRES,
        "all": INFERENCE_REQUIRES
        + OCR_REQUIRES
        + SCENES_REQUIRES
        + PLOTS_REQUIRES
        + QUEUE_REQUIRES
        + POSTGRES_REQUIRES
        + PARQUET_REQUIRES,
    },
    entry_points={
        "console_scripts": [
            "visiofirm = visiofirm.cli:main",
        ]
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: Apache Software License",
        "Operating System :: OS Independent",
    ],
    python_requires=">=3.11",
)
