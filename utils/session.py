"""
Shared Snowpark session for every pipeline step.

Reads the connection settings from the project's .env file and logs in to
Snowflake with key-pair authentication (no password).

Test the connection on its own:

    python utils/session.py
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from snowflake.snowpark import Session

PROJECT_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_SETTINGS = [
    "SNOWFLAKE_ACCOUNT",
    "SNOWFLAKE_USER",
    "SNOWFLAKE_ROLE",
    "SNOWFLAKE_WAREHOUSE",
    "SNOWFLAKE_DATABASE",
    "SNOWFLAKE_PRIVATE_KEY_PATH",
]


def get_session() -> Session:
    """Build a Snowpark session from .env using the service user's private key."""
    load_dotenv(PROJECT_ROOT / ".env")

    missing = [name for name in REQUIRED_SETTINGS if not os.getenv(name)]
    if missing:
        raise SystemExit(
            f"Missing settings in .env: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )

    # A relative key path is read from the project folder, so the scripts
    # work from any working directory.
    key_path = Path(os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"]).expanduser()
    if not key_path.is_absolute():
        key_path = PROJECT_ROOT / key_path
    if not key_path.exists():
        raise SystemExit(
            f"Private key not found at {key_path}. "
            "Run: python scripts/generate_snowflake_keypair.py"
        )

    connection_parameters = {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "user": os.environ["SNOWFLAKE_USER"],
        "role": os.environ["SNOWFLAKE_ROLE"],
        "warehouse": os.environ["SNOWFLAKE_WAREHOUSE"],
        "database": os.environ["SNOWFLAKE_DATABASE"],
        "schema": "RAW",
        "authenticator": "SNOWFLAKE_JWT",
        "private_key_file": str(key_path),
    }
    return Session.builder.configs(connection_parameters).create()


if __name__ == "__main__":
    session = get_session()
    row = session.sql(
        "SELECT CURRENT_USER(), CURRENT_ROLE(), CURRENT_WAREHOUSE(), "
        "CURRENT_DATABASE(), CURRENT_VERSION()"
    ).collect()[0]
    print("Connected to Snowflake with key-pair login")
    print(f"  user:      {row[0]}")
    print(f"  role:      {row[1]}")
    print(f"  warehouse: {row[2]}")
    print(f"  database:  {row[3]}")
    print(f"  version:   {row[4]}")
    session.close()
