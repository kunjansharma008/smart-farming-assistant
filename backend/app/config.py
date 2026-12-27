from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FARM_", extra="ignore")
    database_url: str = "sqlite:///" + (ROOT / "data" / "farming.db").as_posix()
    app_name: str = "Smart Farming Assistant"
    version: str = "0.1.0"
    frontend_origin: str = "http://localhost:5173"
    hosted_scheduler: bool = False


settings = Settings()
