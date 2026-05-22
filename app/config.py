from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "银行流水对账系统"
    version: str = "1.0.0"
    allowed_currencies: list[str] = ["CNY", "RMB", "人民币"]
    default_encoding: str = "utf-8"
    max_file_size: int = 50 * 1024 * 1024

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
