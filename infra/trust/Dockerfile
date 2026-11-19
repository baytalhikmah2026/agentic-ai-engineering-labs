# The trust image: the attestation service and the attestation gate.
FROM python:3.13.18-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv

WORKDIR /app
# The exact library versions from uv.lock, without the dev tools and without our own code yet
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

# Only the trust package of our code goes in
COPY src/sovereign_hq/__init__.py src/sovereign_hq/__init__.py
COPY src/sovereign_hq/trust/ src/sovereign_hq/trust/
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1

# Never run as root inside the cluster
USER 65532
