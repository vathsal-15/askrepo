from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql://askrepo:askrepo_dev_password@localhost:5432/askrepo"
    github_token: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_fallback_models: str = "gemini-3.1-flash-lite,gemini-3.6-flash"
    gemini_prices: dict[str, tuple[float, float]] = Field(default_factory=dict)
    db_pool_size: int = Field(6, ge=0, le=40)
    question_rate_limit: int = Field(30, ge=0)
    index_rate_limit: int = Field(4, ge=0)
    allow_repository_removal: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")


settings = Settings()
