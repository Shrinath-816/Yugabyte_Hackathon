"""Application settings loaded from environment variables and ../.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration matching every key in .env.example."""

    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    MEKO_API_KEY: str = ""
    MEKO_MCP_URL: str = "https://mcp.mekodata.ai/mcp"
    MEKO_REST_URL: str = "https://api.mekodata.ai/api/v1"
    MEKO_USER_AGENT: str = "fixonce/1.0"
    MEKO_ENABLED: bool = True
    MEKO_PORTAL_URL: str = ""
    DEMO_DATAPACK_ID: str = ""
    DEMO_BASE_DATAPACK_ID: str = ""
    EVAL_RESULTS_DATAPACK_ID: str = ""
    SHARING_MODE: Literal["implicit", "auto_promote"] = "implicit"
    MEMORY_VISIBILITY_DELAY_S: int = 5
    GEMINI_API_KEY: str = ""
    MODEL_REASONING: str = "gemini-3.8-flash"
    MODEL_FAST: str = "gemini-2.5-flash"
    EFFORT_REASONING: str = "medium"
    EFFORT_FAST: str = "low"
    PRICES_JSON: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: {
            "gemini-3.8-flash": (1.5, 7.5),
            "gemini-2.5-flash": (0.3, 2.5),
        }
    )
    DATA_DIR: Path = Path("../data")
    RESULTS_DIR: Path = Path("../eval/results")
    DATABASE_URL: str = "sqlite+aiosqlite:///./fixonce.db"
    APP_API_TOKEN: str = "change-me"
    CORS_ORIGINS: str = "http://localhost:5173"
    TURN_LOGGING: Literal["compact", "full"] = "compact"
    ARTIFACTS_ENABLED: bool = True
    BUDGET_FULL: int = 8
    MAX_ATTEMPTS: int = 2
    WORLD_SEED: int = 20261228
    QUOTA_MAX_CONTEXT_SEARCH: int = 200
    QUOTA_MAX_MEMORY_SEARCH: int = 100
    QUOTA_MAX_MEMORY_ADD: int = 1000
    QUOTA_MAX_KB_SEARCH: int = 300
    QUOTA_MAX_TURNS: int = 300
    EVAL_MAX_LLM_USD: float = 50.0

    @property
    def prices(self) -> dict[str, tuple[float, float]]:
        """Return token prices keyed by model ID as (input, output) per MTok."""
        return self.PRICES_JSON


@lru_cache
def get_settings() -> Settings:
    """Return the cached Settings instance."""
    return Settings()
