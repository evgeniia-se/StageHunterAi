Для постоянного запуска на Ubuntu используй [инструкцию systemd](PRODUCTION-RU.md). Она заменяет старые команды установки ниже.

> Для версии 0.0.8 начни с [актуальной инструкции](START_HERE_RU.md). Ниже сохранены указания для предыдущей версии. Старый патч применять не нужно.

# StageHunter 0.0.6

Останови прежнего бота Ctrl+C. Сохрани локальные правки. Из корня v0.0.5 выполни в Bash или Zsh

```bash
source .venv/bin/activate
git apply --check ~/Downloads/StageHunter-AI-v0.0.6.patch && git apply ~/Downloads/StageHunter-AI-v0.0.6.patch
python -m unittest discover -s tests -q
python -m app bot --digest-preview
python -m app bot --daily
```

Если Git показал ошибку, остановись и проверь локальные различия. Новых пакетов нет. Для пустой базы сначала запусти python -m app collect. Привязка владельца описана в TELEGRAM-RU.md. Токен вводится в терминале. В Telegram отправляй только /start с кодом из терминала своему боту.

После 08:00 Europe/Paris бот при первом запуске за день догоняет пропущенный сбор. Первый запуск вечером тоже может сразу отправить сообщение. Обычный bot без --daily отключает автоматизацию. Предпросмотр использует сохранённые записи, создаёт вспомогательные таблицы, ничего не рассылает и не отмечает доставленным.

Утром попадает до пяти вакансий из shortlist и review с определённым направлением и местной локацией. Учитывается первое появление в базе за 72 часа, даже если дата публикации неизвестна. Записи старше 90 дней по дате источника, скрытые, отмеченные отклики и уже отправленные ID пропускаются. Вакансия должна встретиться в текущем сборе на доске работодателя. Дубли с разными ID возможны. При нуле результатов придёт короткая сводка. При полном сбое сбора повтор через 15 минут. При неопределённом результате доставки статус pending блокирует повтор ради защиты от дублей. Посмотри последние статусы через --digest-preview и проверь чат. Режим не запускает LLM и не отправляет резюме.

## Постоянная работа на Linux с systemd

Локальный запуск требует работающей Ubuntu. Чтобы выключать ноутбук, используй отдельный постоянно работающий Linux-хост с постоянным диском. Шаблон рассчитан на каталог ~/StageHunter и Python 3.12. Не запускай одного бота на двух машинах. Перенеси проект без .venv, создай окружение заново, установи python -m pip install . и скопируй локальные конфиги приватно. Перед переносом останови сбор и бота. Для базы по умолчанию создай согласованную копию на исходной машине

```bash
python -c 'import sqlite3; s=sqlite3.connect("file:data/stagehunter.db?mode=ro",uri=True); d=sqlite3.connect("data/transfer.db"); s.backup(d); d.close(); s.close()'
```

Передай копию по SSH на новый хост как ~/StageHunter/data/stagehunter.db, только если там ещё нет базы. Не добавляй базу или секреты в Git. Проверь предпросмотр. Для приватного серверного пользователя в Bash из корня проекта

```bash
umask 077
mkdir -p ~/.config/stagehunter ~/.config/systemd/user
read -rs -p 'Telegram token: ' TOKEN
printf 'STAGEHUNTER_BOT_TOKEN=%s\n' "$TOKEN" > ~/.config/stagehunter/token.env
unset TOKEN
chmod 600 ~/.config/stagehunter/token.env
cp deploy/stagehunter.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now stagehunter.service
systemctl --user status stagehunter.service
```

Для работы после выхода из сеанса на сервере нужен активный пользовательский менеджер systemd. Если политика хоста позволяет, включи loginctl enable-linger "$USER". Не публикуй журналы с кодом привязки. Остановка через systemctl --user disable --now stagehunter.service. Серверный запуск требует проверки на целевой машине.
