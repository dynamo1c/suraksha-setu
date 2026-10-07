from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://suraksha:suraksha@localhost:5432/suraksha"
    graphhopper_url: str = ""            # e.g. http://localhost:8989 ; empty = straight-line fallback
    sms_gateway_secret: str = "change-me"
    sms_gateway_number: str = ""        # the gateway phone's number, given to the app for SMS fallback
    sensor_secret: str = "change-me"
    detector_interval_s: int = 60        # how often the stranded detector runs during an emergency
    shelters_considered: int = 5         # nearest N shelters routed per group (keeps routing fast)
    cors_origins: str = "*"


settings = Settings()
