import os


class Config:
    LISTEN_HOST = os.environ.get("BATPROXY_LISTEN_HOST", "0.0.0.0")
    LISTEN_PORT = int(os.environ.get("BATPROXY_LISTEN_PORT", "1234"))
    MUD_HOST = os.environ.get("BATPROXY_MUD_HOST", "batmud.bat.org")
    MUD_PORT = int(os.environ.get("BATPROXY_MUD_PORT", "23"))

    PG_DSN = os.environ.get(
        "BATPROXY_PG_DSN",
        "postgresql://batmud_remote:batmud2024remote@ugmac-mini:5432/batmud",
    )

    CLIENT_MAPPER_TOGGLE = os.environ.get("BATPROXY_MAPPER_TOGGLE", "on").lower() in ("1", "true", "on", "yes")
    LOG_LEVEL = os.environ.get("BATPROXY_LOG_LEVEL", "INFO").upper()
