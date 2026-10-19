from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://suraksha:suraksha@localhost:5432/suraksha"
    graphhopper_url: str = ""            # e.g. http://localhost:8989 ; empty = straight-line fallback
    sms_gateway_secret: str = "change-me"
    sms_gateway_number: str = ""        # the gateway phone's number, given to the app for SMS fallback
    # Who the gateway phone may text. Comma-separated 10-digit numbers = only those (use this for
    # demos: the simulated Michaung citizens have made-up numbers that may belong to real people).
    # Empty = citizens who registered in the app (privacy consent) or who texted the gateway first.
    sms_send_allow: str = ""
    sms_max_age_min: int = 30            # an outbox text older than this is never sent (stale alert / route)
    sensor_secret: str = "change-me"
    detector_interval_s: int = 60        # how often the stranded detector runs during an emergency
    sms_cost_inr: float = 0.25            # rough cost of one SMS on a prepaid pack (broadcast preview only)
    location_retention_days: int = 30    # services/privacy.py: locations deleted this long after a declared emergency ends
    shelters_considered: int = 5         # nearest N shelters routed per group (keeps routing fast)
    cors_origins: str = "*"
    # Passcode for the official dashboard (X-Official-Key header). Demo default; change it in
    # .env for any real deployment. An empty value turns the check off (local development only).
    official_key: str = "suraksha2026"
    # Live All-India feeds (services/live_feeds.py). Google's Flood Forecasting API is optional.
    google_flood_api_key: str = ""
    live_cache_path: str = "/tmp/suraksha_live_cache.json"
    live_weather_ttl_s: int = 3600       # Open-Meteo models update hourly; also keeps us far below its free daily limit
    live_flood_ttl_s: int = 3600         # GloFAS is daily


settings = Settings()
