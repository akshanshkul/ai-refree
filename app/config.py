"""Settings, read from the .env file in the project folder."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    database_url: str = ""
    data_dir: Path = Path("data")
    video_dir: Path = Path("videos")
    image_dir: Path = Path("table_images")

    clip_before_s: float = 5.0
    clip_after_s: float = 3.0
    record_crf: int = 23
    camera_width: int = 1920
    camera_height: int = 1080
    camera_fps: int = 60
    preview_width: int = 960
    preview_fps: int = 20

    show_detection: bool = True
    detector: str = "none"  # "none" or "dummy"
    webhook_url: str = ""

    def model_post_init(self, _context) -> None:
        for name in ("data_dir", "video_dir", "image_dir"):
            path = getattr(self, name)
            if not path.is_absolute():
                setattr(self, name, ROOT / path)

    @property
    def db_url(self) -> str:
        """The address, naming the PostgreSQL driver that the app installs."""
        scheme, separator, rest = self.database_url.partition("://")
        if scheme in ("postgres", "postgresql"):
            scheme = "postgresql+psycopg"
        return scheme + separator + rest


settings = Settings()
