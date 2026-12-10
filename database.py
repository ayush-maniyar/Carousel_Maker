
import os

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()


def get_connection():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured.")

    try:
        return psycopg.connect(
            database_url,
            connect_timeout=10,
            row_factory=dict_row,
        )
    except psycopg.Error as exc:
        raise RuntimeError(
            "Could not connect to the PostgreSQL database."
        ) from exc
