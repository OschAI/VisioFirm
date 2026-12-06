from setuptools import setup, find_packages

# Serving annotations and running models are separate jobs with wildly
# different footprints, so they are separate installs:
#
#   pip install visiofirm               platform + UI + API
#   pip install 'visiofirm[inference]'  adds the model stack
#   pip install 'visiofirm[all]'        everything
PLATFORM_REQUIRES = [
    "fastapi>=0.165.0",
    "uvicorn>=0.55.0",
    "pydantic>=2.14",
    "pydantic-settings>=2.0.0",
    # One schema definition, two dialects: SQLite by default, PostgreSQL when a
    # deployment outgrows a single file.  Alembic carries the upgrade path.
    "SQLAlchemy>=2.0.36",
    "alembic>=1.14",
    "PyJWT>=2.10.0",
    "bcrypt>=4.2.0",
    "python-multipart>=0.0.20",
    "Werkzeug>=3.1.3",
    "Jinja2>=3.1.4",
    "Pillow>=11.0.0",
    "numpy>=1.26",
    # contrib for the legacy trackers, headless because VisioFirm never opens a
    # window.  ultralytics declares a hard `opencv-python` requirement, so
    # installing [inference] pulls a second build into the same `cv2` package;
    # the Dockerfile and CI both reinstall contrib last to undo that.
    "opencv-contrib-python-headless>=5.1",
    "requests>=2.31.0",
    "PyYAML>=6.0.2",
    "filelock>=3.16",
    "psutil>=7.0.0",
    "rarfile>=4.2",
    "rapidfuzz>=3.13.0",
    "tqdm>=4.67.1",
]

INFERENCE_REQUIRES = [
    "torch>=2.15.0",
    "torchvision>=0.29.2",
    "ultralytics>=8.4.227",
    "transformers>=5.26.0",
    "networkx>=3.4.2",
    # The vendored MoGe-2 depth backend: scipy solves for the focal length and
    # shift, huggingface-hub fetches the checkpoint.  See
    # visiofirm/inference/moge/VENDOR.md for why it is vendored rather than
    # installed -- MoGe is not on PyPI and pulls a CUDA extension.
    "scipy>=1.11",
    "huggingface-hub>=0.26",
]

PLOTS_REQUIRES = ["matplotlib>=3.8.0"]

# Only needed to spread jobs across processes; the default in-process backend
# needs nothing extra.
QUEUE_REQUIRES = ["redis>=5.0"]

# PostgreSQL is opt-in: the default single-file SQLite install needs no driver.
POSTGRES_REQUIRES = ["psycopg[binary]>=3.2"]

# Building the documentation site; the sources read fine as Markdown without it.
DOCS_REQUIRES = ["mkdocs>=1.6", "mkdocs-material>=9.5"]

# What CI runs; `pip install -e '.[dev]'` reproduces it.
DEV_REQUIRES = ["pytest>=8.0", "httpx>=0.27", "ruff>=0.8"] + DOCS_REQUIRES


def get_version():
    with open('visiofirm/__init__.py', 'r', encoding='utf-8') as f:
        for line in f:
            if line.startswith('__version__'):
                return line.split('=')[1].strip().strip("'\"")
    raise RuntimeError('Unable to find version string in visiofirm/__init__.py')

with open('README.md', 'r', encoding='utf-8') as f:
    long_description = f.read()

setup(
    name='visiofirm',
    version=get_version(),
    author='Safouane El Ghazouali',
    author_email='safouane.elghazouali@gmail.com',
    description='Fast almost fully automated image annotation tool for computer vision tasks detection, oriented bounding boxes and segmentation.',
    long_description=long_description,
    long_description_content_type='text/markdown',
    url='https://github.com/OschAI/VisioFirm',
    packages=find_packages(),
    include_package_data=True,
    # Alembic looks these up on disk at runtime; they are not imported, so
    # find_packages() would not carry them into the wheel on its own.
    package_data={"visiofirm": ["db/migrations/*.py", "db/migrations/*.mako",
                                "db/migrations/versions/*.py",
                                # Apache 2.0 requires the notice to travel with
                                # the vendored DINOv2 and MoGe code.
                                "inference/moge/VENDOR.md",
                                "inference/moge/vendor/LICENSE"]},
    # Platform: the API, the UI and storage.  No torch -- roughly 120 MB of
    # dependencies rather than 1.9 GB, so a server that only serves annotation
    # work does not carry a machine-learning stack it never calls.
    install_requires=PLATFORM_REQUIRES,
    extras_require={
        "inference": INFERENCE_REQUIRES,
        "plots": PLOTS_REQUIRES,
        "queue": QUEUE_REQUIRES,
        "postgres": POSTGRES_REQUIRES,
        "docs": DOCS_REQUIRES,
        "dev": DEV_REQUIRES,
        "all": INFERENCE_REQUIRES + PLOTS_REQUIRES + QUEUE_REQUIRES + POSTGRES_REQUIRES,
    },
    entry_points={
        'console_scripts': [
            'visiofirm = visiofirm.cli:main',
        ]
    },
    classifiers=[
        'Programming Language :: Python :: 3',
        'License :: OSI Approved :: Apache Software License',
        'Operating System :: OS Independent',
    ],
    python_requires='>=3.11',
)