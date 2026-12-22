# The API, the worker and the operator commands share this image.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers

# pg_dump must be the server's version: newer ones write settings that older servers refuse.
# libatomic1 is for the Node.js that Playwright brings along.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates libatomic1 postgresql-common \
 && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
 && apt-get install -y --no-install-recommends postgresql-client-16 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml requirements.lock alembic.ini ./
COPY src ./src
COPY migrations ./migrations
# The lock file also pins test tools. Used as a constraint, it installs only what the app needs.
RUN pip install --no-cache-dir -c requirements.lock -e . \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --uid 10001 --create-home vibe && install -d -o vibe -g vibe /data /backups
USER vibe
EXPOSE 8000
CMD ["uvicorn", "--factory", "vibe_audit.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-server-header"]
