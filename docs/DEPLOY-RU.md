# StageHunter 0.0.7 — подготовка к переезду

До аренды сервера все шаги выполняются локально. Патч рассчитан на 0.0.6.
Останови предыдущего бота. В корне проекта выполни

```bash
source .venv/bin/activate
git apply --check ~/Downloads/StageHunter-AI-v0.0.7.patch && git apply ~/Downloads/StageHunter-AI-v0.0.7.patch
python -m unittest discover -s tests -q
python -m app backup
python -m app boards
python -m app collect
python -m app runs
```

При ошибке Git не применяй патч принудительно. Проверяй вывод каждой команды.
Команда backup берёт базу из конфигурации, сохраняет копию в backups/ с правами 600 и проверяет целостность SQLite.
Профиль и локальный TOML копируй отдельно приватным способом. Резервные копии создаются вручную.
Для проверки восстановления укажи новый свободный путь, заменив имя файла на результат backup.

```bash
python -m app restore backups/ИМЯ.db --to data/check.db
```

Дополнительные доски подключены через стандартный реестр. Для локального отключения отдельной доски добавь в config/search.local.toml блок с её provider, slug, company и enabled=false. После первого сбора даты первого обнаружения могут относиться к давно созданным объявлениям.

## Linux и Docker Compose v2

При стандартном пути data/stagehunter.db из папки проекта

```bash
bash deploy/container.sh check
```

Проверка собирает образ, выводит источники и показывает локальное превью без отправки. Для первой сборки нужен интернет. Хостовые data, backups и config подключены в контейнер. Если изменён путь к базе, помести её внутри data/ и используй относительный путь. Не запускай через sudo. Не публикуй вывод docker inspect и не отправляй секреты. Пользователи с доступом к Docker могут прочитать переменные контейнера.

## Когда сервер будет выбран

1. Установи Docker Engine и Compose v2 на Linux. Разверни проект из архива под отдельным пользователем. Останови локального бота, повтори backup. Через SSH передай последнюю копию в backups/ и личные настройки в config/. Не копируй токены в Git.
2. Если на сервере нет рабочей БД, восстанови её в чистом каталоге проекта. Подставь имя копии. При существующей базе восстановление прервётся без перезаписи.

```bash
mkdir -p data backups
export LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)"
docker compose build
docker compose run --rm stagehunter restore backups/ИМЯ.db
bash deploy/container.sh check
```

3. Только когда готова к реальной рассылке, запусти один экземпляр. После 08:00 по Парижу возможна немедленная отправка. Токен вводится в терминале. Не используй одновременно сервис systemd из v0.0.6 и Docker.

```bash
bash deploy/container.sh start
bash deploy/container.sh logs
```

4. Проверь меню и сохранённые вакансии на телефоне. Для остановки выполни bash deploy/container.sh stop. Данные остаются на диске. Резервную копию делай регулярно и храни также вне сервера. Для копии из работающего контейнера используй docker compose exec stagehunter python -m app backup.
