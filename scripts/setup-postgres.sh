#!/usr/bin/env bash
# Installs PostgreSQL if needed, creates the app's user and database, and
# writes the address into .env. Safe to run again: the data is kept.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v pg_lsclusters >/dev/null || [ -z "$(pg_lsclusters -h)" ]; then
    sudo apt-get update
    sudo apt-get install -y postgresql
fi
sudo service postgresql start

# From / because the postgres user may not read your home folder.
as_postgres() { (cd / && sudo -u postgres psql -v ON_ERROR_STOP=1 -qtA "$@"); }
for _ in $(seq 20); do as_postgres -c 'SELECT 1' >/dev/null 2>&1 && break; sleep 0.5; done

port=$(as_postgres -c 'SHOW port')
password=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
if [ -z "$(as_postgres -c "SELECT 1 FROM pg_roles WHERE rolname = 'referee'")" ]; then
    as_postgres -c "CREATE ROLE referee LOGIN"
fi
# Through standard input, so the password does not show in the process list.
as_postgres <<< "ALTER ROLE referee LOGIN PASSWORD '$password'"
if [ -z "$(as_postgres -c "SELECT 1 FROM pg_database WHERE datname = 'referee'")" ]; then
    as_postgres -c "CREATE DATABASE referee OWNER referee"
fi

[ -f .env ] || cp .env.example .env
sed -i '/^DATABASE_URL=/d' .env
echo "DATABASE_URL=postgresql://referee:$password@localhost:$port/referee" >> .env
chmod 600 .env
echo "The database is ready. Start the app with:  bash scripts/start.sh"
