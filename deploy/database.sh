#!/bin/sh
# Runs once, when the database is made. The servers sign in as footnote_app, which sees only what the
# current person may see.
psql -v ON_ERROR_STOP=1 -v password="$APP_PASSWORD" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
create role footnote_app login password :'password';
SQL
