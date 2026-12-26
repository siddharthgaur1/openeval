from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://openeval:openeval@localhost:5432/openeval"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "change-me-in-prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    # Defaults to a local Ollama model so a fresh install never calls a paid API by accident.
    judge_model: str = "ollama/llama3"
    rate_limit_per_minute: int = 120
    # Webhook URLs come from users, so by default they can't reach this server's own network.
    webhook_allow_private_urls: bool = False

    # Lets anyone open a read-only project of sample data without an account (POST /auth/guest).
    demo_guest: bool = False

    class Config:
        env_file = ".env"


settings = Settings()
