# syntax=docker/dockerfile:1.7
# One image for every Lambda function; each function sets its handler through CMD
# (Terraform `image_config.command`). Build the production image with `--target runner`.

# Shared by the slim build stages and the Lambda runner so compiled wheels match.
ARG PYTHON_VERSION=3.13
ARG UV_VERSION=0.11.8

# ---------------------------------------------------------------------------
# base: pinned Python, working dir, non-root user
# ---------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-trixie AS base

ARG APP_USER=app
ARG APP_UID=10001

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

WORKDIR /app

RUN groupadd --system --gid ${APP_UID} ${APP_USER} \
 && useradd --system --uid ${APP_UID} --gid ${APP_USER} --no-create-home --shell /usr/sbin/nologin ${APP_USER}

# ---------------------------------------------------------------------------
# uv-base: base + uv
# ---------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv-bin

FROM base AS uv-base

COPY --from=uv-bin /uv /uvx /usr/local/bin/

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

# ---------------------------------------------------------------------------
# dev: full project with dev dependencies, for local development and CI tests
# ---------------------------------------------------------------------------
FROM uv-base AS dev

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --frozen --no-install-project

COPY . .

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen \
 && chown -R app:app /app

USER app

# ---------------------------------------------------------------------------
# export-deps: hash-pinned requirements.txt from uv.lock, no dev dependencies
# ---------------------------------------------------------------------------
FROM uv-base AS export-deps

RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /requirements.txt -q

# ---------------------------------------------------------------------------
# deps: install the exported requirements with pip into a standalone directory
# ---------------------------------------------------------------------------
FROM base AS deps

COPY --from=export-deps /requirements.txt /tmp/requirements.txt

RUN pip install --require-hashes --no-deps --target /opt/deps -r /tmp/requirements.txt

# ---------------------------------------------------------------------------
# runner: production Lambda image on the AWS Python base. Its /lambda-entrypoint.sh
# starts the runtime client (and its bundled emulator when run outside Lambda).
# ---------------------------------------------------------------------------
FROM public.ecr.aws/lambda/python:${PYTHON_VERSION} AS runner

# No USER here: Lambda always runs the function as its own non-root user.
COPY --from=deps /opt/deps ${LAMBDA_TASK_ROOT}

COPY src/ ${LAMBDA_TASK_ROOT}/

# The only config in the image, in the last layer. Personal inputs live only in S3.
ENV PIPELINE_CONFIG=${LAMBDA_TASK_ROOT}/config/pipeline.yaml
COPY config/pipeline.yaml ${LAMBDA_TASK_ROOT}/config/pipeline.yaml
