# syntax=docker/dockerfile:1
# The hint image: the Python API (backend/) with the built Vue app (frontend/), which the API serves. Build it from the
# root of the repository:
#
#   docker build -f docker/Dockerfile -t hint .
#
# The `dev` target is the image of the dev stack (docker-compose.yml): only the dependencies, with the code mounted over
# /app. The last target, the default, is the image that is deployed.

# The Node version of frontend/.nvmrc and of CI
ARG NODE_VERSION=24
ARG PYTHON_VERSION=3.14

# ---- The front end, built into /frontend/dist
FROM node:${NODE_VERSION}-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# build-only: CI checks the types (./dev lint frontend), so the image does not do it again
RUN npm run build-only

# ---- Python and the locked dependencies of the API, in /opt/venv
FROM python:${PYTHON_VERSION}-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
# The venv lives outside /app so that the dev stack can mount the source over /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- The dev stack's image: docker-compose.yml mounts backend/ at /app and the front-end build at /static, and gives
# the command (fastapi dev, with reload)
FROM base AS dev
EXPOSE 8080

# ---- The deployed image
FROM base AS app
COPY backend/app ./app
COPY --from=frontend /frontend/dist /static
COPY docker/entrypoint.sh /usr/local/bin/hint-entrypoint
# Where the API finds the front end, the uploads and hintr's results. The deployment mounts /uploads and /results, which
# hintr sees at the same paths. The other settings (database, hintr, Auth0, ...) come from HINT_* variables.
ENV HINT_STATIC_DIR=/static HINT_UPLOAD_DIR=/uploads HINT_RESULTS_DIR=/results
# It runs as root, so that it can write the files that are already on the mounted shares (non-root: hivtools/hint#1257)
EXPOSE 8080
# The git commit of the build, which CI passes, served at GET /meta/version. Last, as it changes on every build.
ARG GIT_SHA
ENV HINT_BUILD_COMMIT=$GIT_SHA
ENTRYPOINT ["/usr/local/bin/hint-entrypoint"]
