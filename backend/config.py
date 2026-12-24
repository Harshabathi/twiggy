from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./twiggy.db"
    secret_key: str = "change-me"
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_input_usd_per_mtok: float | None = None  # unset: cost is reported as null
    llm_output_usd_per_mtok: float | None = None
    confirmation_ttl_seconds: int = 300
    high_value_threshold: int = 2000
    order_step_seconds: int = Field(30, gt=0)  # simulator time per status
    public_base_url: str = "http://localhost:8000"  # where clients reach this server
    token_ttl_days: int | None = None  # None: tokens never expire


settings = Settings()
