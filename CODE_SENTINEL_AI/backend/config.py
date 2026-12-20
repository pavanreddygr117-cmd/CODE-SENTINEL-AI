"""Central configuration, read from environment variables (and .env if present)."""
import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv is optional at runtime
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_path: Path
    max_upload_bytes: int
    rate_limit_per_minute: int
    llm_provider: str
    llm_api_key: str
    llm_model: str
    llm_base_url: str
    github_token: str
    github_webhook_secret: str
    semgrep_config: str
    static_tool_timeout: int
    sandbox_enabled: bool


def _sqlite_path(url: str) -> Path:
    if not url.startswith("sqlite:///"):
        raise ValueError("Only sqlite:/// URLs are supported at this stage (PostgreSQL is planned).")
    p = Path(url[len("sqlite:///"):])
    return p if p.is_absolute() else BASE_DIR / p


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        database_path=_sqlite_path(os.getenv("DATABASE_URL", "sqlite:///data/code_sentinel.db")),
        max_upload_bytes=int(float(os.getenv("MAX_UPLOAD_MB", "2")) * 1024 * 1024),
        rate_limit_per_minute=int(os.getenv("RATE_LIMIT_PER_MINUTE", "60")),
        llm_provider=os.getenv("LLM_PROVIDER", "anthropic").lower(),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        github_token=os.getenv("GITHUB_TOKEN", ""),
        github_webhook_secret=os.getenv("GITHUB_WEBHOOK_SECRET", ""),
        semgrep_config=os.getenv("SEMGREP_CONFIG", "auto"),
        static_tool_timeout=int(os.getenv("STATIC_TOOL_TIMEOUT", "120")),
        sandbox_enabled=_bool("SANDBOX_ENABLED", False),
    )
