"""
Shared configuration for all WatcherService components.
Reads from environment variables with sensible defaults for local Docker Compose.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # PostgreSQL
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_user: str = "watcher"
    postgres_password: str = "watcherpass"
    postgres_db: str = "watcherdb"

    # Redis
    redis_host: str = "redis"
    redis_port: int = 6379

    # RabbitMQ
    rabbitmq_host: str = "rabbitmq"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = "guest"
    rabbitmq_password: str = "guest"
    rabbitmq_queue: str = "notifications"

    # SendGrid
    sendgrid_api_key: str = ""
    sendgrid_from_email: str = "alerts@watcherservice.dev"

    # Polling intervals (seconds)
    poll_interval: int = 30
    eval_interval: int = 10

    @property
    def database_url(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    class Config:
        env_prefix = "WATCHER_"


settings = Settings()
