#!/usr/bin/env bash
# Run from a terminal. No tokens on the command line or in the repository.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
python=.venv/bin/python
if [[ ! -x "$python" ]]; then
    echo "Сначала создай .venv по инструкции в docs/START_HERE_RU.md" >&2
    exit 2
fi
case "${1:-help}" in
    check)
        "$python" -m app demo >/dev/null
        "$python" -m app bot --demo --digest-preview
        ;;
    preview)
        exec "$python" -m app bot --digest-preview
        ;;
    collect)
        "$python" -m app collect
        ;;
    local)
        unset OPENAI_API_KEY STAGEHUNTER_AI_BOARDS
        export STAGEHUNTER_AI_PROVIDER=ollama
        if [[ -n "${2:-}" ]]; then
            exec "$python" -m app analyze --id "$2"
        fi
        exec "$python" -m app bot --daily
        ;;
    start)
        export STAGEHUNTER_AI_PROVIDER=off
        unset OPENAI_API_KEY STAGEHUNTER_AI_BOARDS
        exec "$python" -m app bot --daily
        ;;
    ai)
        export STAGEHUNTER_AI_PROVIDER=openai
        if [[ -z "${STAGEHUNTER_AI_BOARDS:-}" ]]; then
            "$python" -m app boards
            echo "OpenAI API оплачивается отдельно. Для разбора отправляется фрагмент объявления."
            echo "Укажи разрешённые источники provider/scope через запятую. Пустая строка отменит запуск."
            read -r -p "Источники: " STAGEHUNTER_AI_BOARDS
        fi
        [[ -n "${STAGEHUNTER_AI_BOARDS// /}" ]] || exit 2
        if [[ -z "${OPENAI_API_KEY:-}" ]]; then
            read -rs -p "Ключ OpenAI API (скрытый ввод): " OPENAI_API_KEY
            echo
        fi
        [[ -n "$OPENAI_API_KEY" ]] || exit 2
        export OPENAI_API_KEY STAGEHUNTER_AI_BOARDS
        exec "$python" -m app bot --daily
        ;;
    export)
        exec "$python" -m app export
        ;;
    *)
        printf '%s\n' 'bash run.sh check    — демонстрация без сети' \
                      'bash run.sh collect  — собрать вакансии без отправки' \
                      'bash run.sh preview  — показать утреннюю подборку без отправки' \
                      'bash run.sh start    — запустить Telegram с локальным подбором' \
                      'bash run.sh local    — Telegram с бесплатным локальным ИИ Ollama' \
                      'bash run.sh local ID — локальный разбор одной вакансии' \
                      'bash run.sh ai       — запустить Telegram с ИИ для разрешённых источников' \
                      'bash run.sh export   — сохранить историю откликов в CSV'
        ;;
esac
