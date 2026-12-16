#!/bin/sh
# Prepare the database and demo accounts, then start the API.
set -e
mkdir -p "$VGPP_VAR_DIR/db" "$VGPP_VAR_DIR/media"
python manage.py migrate --noinput
python manage.py seed_demo
# District, Block and Panchayat logins: from users.csv in the data volume, or (demo only) data/demo_users.csv
# if that file was put in the code. It holds plain passwords: delete it before any production build.
USERS_CSV="${VGPP_USERS_CSV:-$VGPP_VAR_DIR/users.csv}"
[ -f "$USERS_CSV" ] || USERS_CSV="data/demo_users.csv"
if [ -f "$USERS_CSV" ]; then
  python manage.py load_users "$USERS_CSV" || echo "WARNING: the logins in $USERS_CSV were not loaded"
fi
exec gunicorn vgpp_api.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 8 --timeout 120 --access-logfile -
