from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Labor Exposure & Layered Oversight Intelligence"
    API_V1_STR: str = "/api/v1"

    # URL de connexion asynchrone à PostgreSQL via le driver asyncpg
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres_password@localhost:5432/labor_oversight_db"

    # Provider LLM : 'auto' privilégie Mistral si MISTRAL_API_KEY est défini, sinon Gemini
    LLM_PROVIDER: Literal["auto", "mistral", "gemini"] = "auto"

    # Mistral AI (Primary + Independent Layer-2 Monitor)
    MISTRAL_API_KEY: SecretStr | None = None
    MISTRAL_PRIMARY_MODEL: str = "mistral-small-latest"
    MISTRAL_MONITOR_MODEL: str = "mistral-medium-latest"

    # Google Gemini (Primary + Independent Layer-2 Monitor)
    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    GEMINI_MONITOR_MODEL: str = "gemini-3.5-flash-lite"

    # Paramètres pipeline & surveillance en couches
    MAX_ENQUEUE_PER_RUN: int = 15
    OVERSIGHT_L2_SAMPLE_RATE: float = 0.25
    OVERSIGHT_ENABLE_L2: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def resolve_provider(self) -> Literal["mistral", "gemini"]:
        """Détermine le provider LLM actif selon la configuration et les clés présentes."""
        if self.LLM_PROVIDER == "mistral":
            return "mistral"
        if self.LLM_PROVIDER == "gemini":
            return "gemini"
        if self.MISTRAL_API_KEY and self.MISTRAL_API_KEY.get_secret_value().strip():
            return "mistral"
        if self.GEMINI_API_KEY and self.GEMINI_API_KEY.get_secret_value().strip():
            return "gemini"
        return "mistral"


settings = Settings()
