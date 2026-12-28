#!/bin/sh
# Start a new version without a pause: new servers first, then stop the old ones when their answers
# are finished. Run it after git pull:  sh deploy/update.sh
set -e
cd "$(dirname "$0")"
docker compose build
docker compose run --rm migrate
old=$(docker compose ps -q server)
count=$(echo "$old" | wc -l)
docker compose up -d --no-deps --no-recreate --wait --scale server=$((count * 2)) server
docker stop $old
docker rm $old
docker compose up -d --wait # the page and the rest, if they changed
