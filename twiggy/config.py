"""All configuration comes from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://postgres:twiggy@127.0.0.1:5433/twiggy"
    public_base_url: str = "http://localhost:8000"
    # Set by Vercel; used when PUBLIC_BASE_URL is not given.
    vercel_project_production_url: str = ""

    # LLM providers. Every one is optional: with none, Genie runs on its rule engine.
    groq_api_key: str = ""
    cloudflare_api_token: str = ""
    cloudflare_account_id: str = ""
    google_api_key: str = ""
    openrouter_api_key: str = ""
    ollama_base_url: str = ""
    genie_models: str = ""  # overrides the fallback chain, e.g. "groq:openai/gpt-oss-20b,rules"

    # Order simulator: real seconds that stand in for one simulated minute of cooking or riding.
    sim_seconds_per_minute: float = 3.0
    confirmation_ttl_seconds: int = 600

    @property
    def base_url(self) -> str:
        if self.vercel_project_production_url and "localhost" in self.public_base_url:
            return f"https://{self.vercel_project_production_url}"
        return self.public_base_url.rstrip("/")


@lru_cache
def settings() -> Settings:
    return Settings()
