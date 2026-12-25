# syntax=docker/dockerfile:1
# La aplicación entera en una imagen: el servidor y la interfaz que sirve.
#   docker build -t atalaya .
#   docker run -p 127.0.0.1:8000:8000 -v atalaya:/data atalaya
# Con PostgreSQL, compose.yaml; y con un dominio propio y HTTPS, además compose.https.yaml.

# La interfaz compilada es la misma en cualquier procesador: se hace una sola vez.
FROM --platform=$BUILDPLATFORM node:26-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend ./
RUN npx vite build

FROM python:3.13-slim AS server
WORKDIR /build
RUN python -m venv /opt/atalaya
ENV PATH=/opt/atalaya/bin:$PATH
# Primero solo las dependencias: esta capa sirve mientras no cambien.
COPY backend/pyproject.toml backend/constraints.txt ./
RUN python -c "import tomllib; \
all = tomllib.load(open('pyproject.toml', 'rb'))['project']; \
print(*all['dependencies'], *all['optional-dependencies']['anthropic'], sep='\n')" > needs.txt \
    && pip install --no-cache-dir -c constraints.txt -r needs.txt
COPY backend/app ./app
RUN pip install --no-cache-dir --no-deps . \
    && python -m compileall -q /opt/atalaya/lib/python3.13/site-packages/app

FROM python:3.13-slim
LABEL org.opencontainers.image.title="Atalaya" \
      org.opencontainers.image.description="Gestión de proyectos con IA" \
      org.opencontainers.image.source="https://github.com/rleonardodev/ai"
COPY --from=server /opt/atalaya /opt/atalaya
COPY --from=web /web/dist /srv/web

# Sin privilegios, y con un solo sitio donde escribir.
RUN useradd --uid 10001 --no-create-home --home-dir /data atalaya \
    && install -d -o atalaya -g atalaya /data
WORKDIR /data
VOLUME /data
USER atalaya

ENV PATH=/opt/atalaya/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    WEB_DIST=/srv/web \
    DATABASE_URL=sqlite+aiosqlite:////data/atalaya.db

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=2s CMD ["python", "-c", \
    "import urllib.request as web; web.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

# Un proceso por instalación: los avisos en directo y las rutinas viven en él. Al parar no se
# espera a las conexiones abiertas de los avisos, que no terminan nunca.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--no-server-header", "--timeout-graceful-shutdown", "5"]
