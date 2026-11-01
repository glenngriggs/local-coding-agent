def database_url(env: dict[str, str]) -> str:
    return env.get("DB_URL", "")
