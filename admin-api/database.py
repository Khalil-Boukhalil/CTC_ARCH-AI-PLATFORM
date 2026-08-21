import os
from contextlib import closing
from pathlib import Path

import httpx
import psycopg2
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def get_openwebui_users(admin_token):
    openwebui_url = os.getenv("OPENWEBUI_BASE_URL")
    if not openwebui_url:
        raise ValueError("OPENWEBUI_BASE_URL is not configured")

    response = httpx.get(
        f"{openwebui_url.rstrip('/')}/api/v1/users/all",
        headers={"Authorization": f"Bearer {admin_token}"},
        timeout=5.0,
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"Open WebUI users endpoint returned HTTP {response.status_code}"
        )

    data = response.json()
    users = data.get("users")
    if not isinstance(users, list):
        raise ValueError("Open WebUI users response has an invalid format")

    return [
        {
            "id": user["id"],
            "name": user.get("name"),
            "email": user.get("email"),
            "role": user.get("role"),
        }
        for user in users
    ]


def get_usage_by_user():
    required_variables = [
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ]
    missing = [name for name in required_variables if not os.getenv(name)]
    if missing:
        raise ValueError(f"Missing configuration: {', '.join(missing)}")

    query = """
        SELECT
            metadata->>'user_api_key_user_id' AS user_id,
            COUNT(*) AS requests,
            COALESCE(SUM(prompt_tokens), 0) AS input_tokens,
            COALESCE(SUM(completion_tokens), 0) AS output_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(spend), 0) AS cost
        FROM "LiteLLM_SpendLogs"
        WHERE NULLIF(metadata->>'user_api_key_user_id', '') IS NOT NULL
          AND metadata->>'user_api_key_user_id' <> 'default_user_id'
          AND status = 'success'
        GROUP BY metadata->>'user_api_key_user_id'
    """

    connection = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST"),
        port=os.getenv("POSTGRES_PORT"),
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        connect_timeout=5,
    )
    with closing(connection):
        with connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()

    return {
        row[0]: {
            "requests": row[1],
            "input_tokens": row[2],
            "output_tokens": row[3],
            "total_tokens": row[4],
            "cost": float(row[5]),
        }
        for row in rows
    }


def get_model_usage_rows():
    """Return successful final-model usage at user/model/provider grain."""

    required_variables = [
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ]
    missing = [name for name in required_variables if not os.getenv(name)]
    if missing:
        raise ValueError(f"Missing configuration: {', '.join(missing)}")

    query = """
        SELECT
            metadata->>'user_api_key_user_id' AS user_id,
            COALESCE(NULLIF(model_group, ''), NULLIF(model, ''), 'unknown-model') AS model,
            NULLIF(model, '') AS model_identifier,
            NULLIF(custom_llm_provider, '') AS provider,
            status,
            COUNT(*) AS requests,
            COALESCE(SUM(prompt_tokens), 0) AS input_tokens,
            COALESCE(SUM(completion_tokens), 0) AS output_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(spend), 0) AS cost
        FROM "LiteLLM_SpendLogs"
        WHERE NULLIF(metadata->>'user_api_key_user_id', '') IS NOT NULL
          AND metadata->>'user_api_key_user_id' <> 'default_user_id'
          AND status = 'success'
        GROUP BY
            metadata->>'user_api_key_user_id',
            COALESCE(NULLIF(model_group, ''), NULLIF(model, ''), 'unknown-model'),
            NULLIF(model, ''),
            NULLIF(custom_llm_provider, ''),
            status
    """

    connection = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST"),
        port=os.getenv("POSTGRES_PORT"),
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        connect_timeout=5,
    )
    with closing(connection):
        with connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()

    return [
        {
            "user_id": row[0],
            "model": row[1],
            "model_identifier": row[2],
            "provider": row[3],
            "status": row[4],
            "requests": row[5],
            "input_tokens": row[6],
            "output_tokens": row[7],
            "total_tokens": row[8],
            "cost": float(row[9]),
        }
        for row in rows
    ]
