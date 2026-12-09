#!/bin/sh
# Runs on every container start. Every step is idempotent, so restarts
# are safe.
set -e

python manage.py migrate --noinput
python manage.py import_stations

if [ -n "$DJANGO_SUPERUSER_USERNAME" ]; then
  python manage.py createsuperuser --noinput 2>/dev/null \
    || echo "Admin user already exists."
fi

exec "$@"
