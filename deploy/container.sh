#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
umask 077
export LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)"
mkdir -p data backups cv
case "${1:-}" in
  check)
    docker compose config --quiet
    docker compose build
    docker compose run --rm --no-deps stagehunter boards
    if [ -f data/stagehunter.db ]; then
        docker compose run --rm --no-deps stagehunter bot --digest-preview
    else
        docker compose run --rm --no-deps stagehunter demo
        docker compose run --rm --no-deps stagehunter bot --demo --digest-preview
    fi
    ;;
  start)
    if [ -z "${STAGEHUNTER_BOT_TOKEN:-}" ]; then
      read -rs -p 'Telegram token: ' STAGEHUNTER_BOT_TOKEN
      echo
    fi
    [ -n "$STAGEHUNTER_BOT_TOKEN" ] || exit 1
    export STAGEHUNTER_BOT_TOKEN
    docker compose up -d --build
    ;;
  stop) docker compose down ;;
  logs) docker compose logs --tail=20 ;;
  *) echo "Use check, start, logs or stop"; exit 2 ;;
esac
