"""Settings of Sovereign HQ, read from environment variables and the .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every setting has a type and a safe default. A wrong value stops the program at start."""

    model_config = SettingsConfigDict(
        env_prefix="SHQ_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
    )

    ollama_host: HttpUrl = HttpUrl("http://localhost:11434")
    chat_model: str = Field(default="qwen3.5:4b", min_length=3)
    embed_model: str = Field(default="qwen3-embedding:0.6b", min_length=3)
    request_timeout: float = Field(default=120.0, gt=0, le=600)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    sampling: Literal["logic", "balanced", "creative"] = "logic"
    max_steps: int = Field(default=8, ge=1, le=50)
    token_budget: int = Field(default=12000, ge=500, le=1_000_000)
    history_tokens: int = Field(default=1500, ge=200, le=100_000)
    max_drift: float = Field(default=0.1, gt=0, le=1)
    compress_over: int = Field(default=800, ge=0, le=100_000)
    compress_ratio: float = Field(default=0.5, gt=0, le=1)
    price_per_1k_tokens: float = Field(default=0.0, ge=0)
    data_dir: Path = Path("data")
    profiles_dir: Path = Path("agents/profiles")
    state_db: Path = Path("data/state/hq.sqlite")
    traces_dir: Path = Path("reports/traces")
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8100, ge=1024, le=65535)
    redis_url: str = "redis://localhost:6379/0"
    recall_ttl_days: int = Field(default=30, ge=1, le=3650)
    archive_dir: Path = Path("data/archive")
    archive_after_days: int = Field(default=7, ge=1, le=3650)
    docs_dir: Path = Path("data/seed/docs")
    chunk_size: int = Field(default=600, ge=100, le=4000)
    chunk_overlap: int = Field(default=80, ge=0, le=1000)
    vector_store: Literal["chroma", "pinecone"] = "chroma"
    chroma_url: str = "http://localhost:8000"
    pinecone_url: str = "http://localhost:5080"
    min_similarity: float = Field(default=0.5, ge=0, le=1)
    min_rerank_score: float = Field(default=0.0, ge=-20, le=20)
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    models_dir: Path = Path("data/models")
    graph_path: Path = Path("data/state/graph.json")
    mcp_host: str = "127.0.0.1"
    mcp_port: int = Field(default=8765, ge=1024, le=65535)
    mcp_token: SecretStr = SecretStr("")
    kube_context: str = "kind-sovereign-hq"
    kube_namespace: str = "sovereign-hq"
    validator_model: str = Field(default="qwen3.5:2b", min_length=3)
    small_model: str = Field(default="qwen3.5:2b", min_length=3)
    trust_dir: Path = Path("data/state/trust")
    commerce_dir: Path = Path("data/state/commerce")
    chain_url: str = "http://localhost:8545"
    phoenix_url: str = "http://localhost:6006"
    phoenix_project: str = "sovereign-hq"
    spans_dir: Path = Path("reports/spans")
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "sovereign-hq"
    langsmith_endpoint: str = "https://api.smith.langchain.com/otel/v1/traces"
    judge_model: str = Field(default="qwen3.5:4b", min_length=3)
    evals_dir: Path = Path("reports/evals")
    sim_dir: Path = Path("reports/sim")
    drift_dir: Path = Path("reports/drift")
    datasets_dir: Path = Path("reports/datasets")
    annotation_port: int = Field(default=8230, ge=1024, le=65535)
    prices_file: Path = Path("agents/prices.yaml")
    max_cost_per_task: float = Field(default=0.01, ge=0)
    booking_margin: float = Field(default=0.12, ge=0, le=1)
    golden_dir: Path = Path("evals/golden")
    clusters_dir: Path = Path("reports/clusters")
    contracts_dir: Path = Path("agents/contracts")
    failures_file: Path = Path("data/seed/failures.json")
    invoices_file: Path = Path("data/seed/invoices.json")
    max_heals: int = Field(default=2, ge=1, le=5)
    clean_dir: Path = Path("data/state/clean")
    postmortems_dir: Path = Path("reports/postmortems")
    features_db: Path = Path("data/state/features.duckdb")
    github_token: SecretStr = SecretStr("")
    github_repo: str = ""
    ci_dir: Path = Path("reports/ci")
    ci_logs_dir: Path = Path("data/seed/ci_logs")
    max_ci_retries: int = Field(default=1, ge=0, le=3)
    registry_file: Path = Path("data/state/registry.json")
    p99_limit_ms: float = Field(default=3000.0, gt=0)
    error_rate_limit: float = Field(default=0.05, ge=0, le=1)
    freeze_hours: float = Field(default=2.0, gt=0, le=168)
    issue_file: Path = Path("data/seed/issues/currency-case.txt")
    hot_calls_per_day: int = Field(default=5000, ge=1)
    cpu_dollars_per_hour: float = Field(default=0.05, gt=0)
    max_payback_days: float = Field(default=30.0, gt=0)
    federation_dir: Path = Path("data/state/federation")
    a2a_host: str = "127.0.0.1"
    a2a_port: int = Field(default=8300, ge=1024, le=65535)
    a2a_public_url: str = "http://localhost:8300"
    partners_dir: Path = Path("agents/partners")
    deals_file: Path = Path("data/state/federation/deals.json")
    signed_contracts_dir: Path = Path("data/state/federation/contracts")
    a2a_idp_url: str = "https://localhost:8320"
    sovereign_dir: Path = Path("data/state/sovereign")
    egress_policy_file: Path = Path("agents/egress.yaml")
    egress_log: Path = Path("data/state/sovereign/egress.jsonl")
    residency_file: Path = Path("agents/residency.yaml")
    models_lock_file: Path = Path("data/state/sovereign/models.lock.json")
    brand_dir: Path = Path("agents/brand")
    cloud_base_url: str = "http://localhost:11434/v1"
    cloud_api_key: SecretStr = SecretStr("ollama")
    cloud_model: str = "qwen3.5:4b"
    mqtt_host: str = "localhost"
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    twin_dir: Path = Path("data/state/sovereign/twin")
    compliance_file: Path = Path("agents/compliance.yaml")


@lru_cache
def get_settings() -> Settings:
    """Load the settings once and reuse them everywhere."""
    return Settings()
