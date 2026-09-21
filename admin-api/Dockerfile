FROM python:3.12-slim

ENV PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=8

WORKDIR /app

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY main.py auth.py platform_roles.py lan_access.py lan_cli.py video.py database.py analytics.py costs.py collaboration.py collaboration_jobs.py collaboration_v3.py ./
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests ./tests

EXPOSE 5000

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port 5000 --proxy-headers --forwarded-allow-ips '*' "]
