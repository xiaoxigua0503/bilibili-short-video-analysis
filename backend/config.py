from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
TARGET_CHANNELS = 500
VIDEOS_PER_CHANNEL = 10
TARGET_VIDEOS = TARGET_CHANNELS * VIDEOS_PER_CHANNEL
COMMENT_LIMIT = 50


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    database_url: str = "postgresql+psycopg://gamescope:change-me@127.0.0.1:5433/gamescope"
    crawler_interval: float = 5
    crawler_headless: bool = True
    api_host: str = "127.0.0.1"
    api_port: int = 8000


settings = Settings()
for name in ("data/raw", "data/processed", "data/exports", "logs", ".auth"):
    (ROOT / name).mkdir(parents=True, exist_ok=True)
(ROOT / ".auth").chmod(0o700)
