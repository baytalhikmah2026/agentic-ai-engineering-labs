# The partner image: one partner carrier's A2A agent per container.
FROM python:3.13.18-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv

WORKDIR /app
# The exact library versions from uv.lock, without the dev tools and without our own code yet
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

# Only what a partner needs: settings, federation, the enclave simulator and the partner profiles
COPY src/sovereign_hq/__init__.py src/sovereign_hq/__init__.py
COPY src/sovereign_hq/core/ src/sovereign_hq/core/
COPY src/sovereign_hq/federation/ src/sovereign_hq/federation/
COPY src/sovereign_hq/trust/ src/sovereign_hq/trust/
COPY src/sovereign_hq/sovereign/ src/sovereign_hq/sovereign/
COPY agents/partners/ agents/partners/
COPY agents/egress.yaml agents/egress.yaml
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1

# Each partner keeps its key in a volume, owned by the user the agent runs as
RUN mkdir -p /app/data/state/federation && chown -R 65532:65532 /app/data
USER 65532
ENTRYPOINT ["python", "-m", "sovereign_hq.federation"]
