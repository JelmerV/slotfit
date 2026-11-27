# slotfit online (SPEC §10): `slotfit serve --public` as a non-root user. python:3.14-slim, uv, the `step` extra and
# the shared libraries its OpenCASCADE wheel loads (checked at build time). No Inkscape, Xvfb or Ghostscript: the
# converter formats are unavailable online by design.
#
#   docker build -t slotfit .
#   docker run --rm -p 8080:8080 slotfit            # then open http://localhost:8080 (put TLS in a reverse proxy)
#
# BASE can point at a registry mirror (e.g. mirror.gcr.io/library/python:3.14-slim) where Docker Hub is limited.
ARG BASE=python:3.14-slim
FROM ${BASE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

# Behind a TLS-intercepting proxy, pass its CA as a build secret (never stored in the image) and the standard proxy
# build args:  docker build --secret id=ca,src=proxy-ca.crt --build-arg HTTPS_PROXY=http://proxy:3128 .
# The CA helper prints the options each tool needs when the secret is there, nothing otherwise.
RUN printf '%s\n' '#!/bin/sh' 'if [ -f /run/secrets/ca ]; then echo "$1"; fi' > /usr/local/bin/with-ca \
    && chmod +x /usr/local/bin/with-ca

# libGL and libX11 (with their dependencies) are what the cadquery-ocp wheel needs beyond the slim image.
# APT fetches packages as _apt, which needs read access to the CA certificate.
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get $(with-ca "-o Acquire::https::CaInfo=/run/secrets/ca") update \
    && apt-get $(with-ca "-o Acquire::https::CaInfo=/run/secrets/ca") install -y --no-install-recommends \
        libgl1 libx11-6 libexpat1 \
    && rm -rf /var/lib/apt/lists/*

RUN --mount=type=secret,id=ca,required=false \
    pip install --no-cache-dir $(with-ca "--cert /run/secrets/ca") "uv==0.11.32"

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=secret,id=ca,required=false \
    env $(with-ca "SSL_CERT_FILE=/run/secrets/ca") uv sync --frozen --no-dev --extra step --no-install-project
COPY src ./src
RUN --mount=type=secret,id=ca,required=false \
    chmod -R a+rX src \
    && env $(with-ca "SSL_CERT_FILE=/run/secrets/ca") uv sync --frozen --no-dev --extra step \
    && /app/.venv/bin/python -c "import OCP; from slotfit.importers.steptopo import topology_pass; print('OCP ok')"

RUN useradd --create-home --uid 10001 slotfit
USER slotfit
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8080/health').read() != b'ok')"]
CMD ["slotfit", "serve", "--public", "--host", "0.0.0.0", "--port", "8080"]
