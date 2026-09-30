import os

# Tests must never pick up the developer's real .env values for paths/DB.
os.environ.setdefault("APP_ENV", "test")
