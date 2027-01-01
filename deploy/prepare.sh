#!/usr/bin/env bash
# Validate before saving credentials. Never start a sender from this script.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."
[[ "$PWD" == "$HOME/work/StageHunterAi" ]] || {
    echo 'Шаблоны systemd рассчитаны на ~/work/StageHunterAi' >&2
    exit 2
}
if [[ ! -f config/candidate.local.json ]]; then
    echo 'Создай и проверь config/candidate.local.json по docs/START_HERE_RU.md' >&2
    exit 2
fi
systemd-analyze verify deploy/stagehunter*
secret="$HOME/.config/stagehunter/token.env"
if [[ -f "$secret" ]]; then
    IFS= read -r line < "$secret"
    [[ "$line" == STAGEHUNTER_BOT_TOKEN=* ]] || exit 2
    STAGEHUNTER_BOT_TOKEN=${line#*=}
    unset line
elif [[ -z "${STAGEHUNTER_BOT_TOKEN:-}" ]]; then
    read -rs -p 'Telegram token (скрытый ввод): ' STAGEHUNTER_BOT_TOKEN
    echo
fi
export STAGEHUNTER_BOT_TOKEN
.venv/bin/python -m app doctor --online
mkdir -p "$HOME/.config/stagehunter" "$HOME/.config/systemd/user"
if [[ ! -f "$secret" ]]; then
    ( set -C; printf 'STAGEHUNTER_BOT_TOKEN=%s\n' "$STAGEHUNTER_BOT_TOKEN" > "$secret" )
fi
unset STAGEHUNTER_BOT_TOKEN
chmod 600 "$secret"
.venv/bin/python -m app backup
for unit in deploy/stagehunter*; do
    dest="$HOME/.config/systemd/user/${unit##*/}"
    if [[ -e "$dest" ]] && ! cmp -s "$unit" "$dest"; then
        echo "Существующий файл отличается, проверь вручную: $dest" >&2
        exit 2
    fi
done
for unit in deploy/stagehunter*; do
    cp -n "$unit" "$HOME/.config/systemd/user/"
done
systemctl --user daemon-reload
echo 'Службы подготовлены. Запуск и проверка описаны в docs/PRODUCTION-RU.md.'
