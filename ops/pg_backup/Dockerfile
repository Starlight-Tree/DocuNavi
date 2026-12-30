# 本番 Postgres の定期バックアップ Job のイメージ（手順は docs/pg-backup.md）。pg_dump は 18（移行先の AlloyDB Express が PostgreSQL 18。17 のサーバーも写せる）。
# Debian trixie の標準は 17 なので、PostgreSQL の公式の配布元（PGDG）から入れる。
FROM python:3.14-slim-trixie
ENV PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-18 \
    && rm -rf /var/lib/apt/lists/* \
    && pg_dump --version | grep -Eq '\) 18\.' \
    && pg_restore --version >/dev/null
WORKDIR /app
COPY requirements.txt .
RUN pip install --only-binary :all: --no-cache-dir -r requirements.txt
COPY main.py .
RUN useradd --system --no-create-home runner
USER runner
ENTRYPOINT ["python", "main.py"]
