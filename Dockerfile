FROM node:26.14.0-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    REFYN_PROFILE=hosted REFYN_FRONTEND_DIST=/srv/refyn/frontend \
    REFYN_STORAGE_ROOT=/tmp/refyn/workspaces \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 MALLOC_ARENA_MAX=2
WORKDIR /srv/refyn
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: --no-deps -r requirements.txt \
    && pip check \
    && groupadd --gid 10001 refyn \
    && useradd --uid 10001 --gid 10001 --no-create-home refyn
COPY LICENSE ./LICENSE
COPY backend/app ./app
COPY --from=frontend /build/dist ./frontend
USER 10001:10001
EXPOSE 10000
CMD ["python", "-m", "app.serve"]
