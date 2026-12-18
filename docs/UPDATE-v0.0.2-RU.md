# Обновление StageHunter AI до v0.0.2

У тебя уже есть Git-репозиторий и база с 274 записями. Не удаляй их и не распаковывай новый архив поверх рабочего проекта. Для существующего проекта используй отдельный файл обновления StageHunter-AI-v0.0.2.patch.

## 1. Установить изменения

Сохрани patch из чата, открой терминал в корне своего StageHunter. Прекрати текущие процессы сбора, если они запущены. Проверь чистоту репозитория:

```bash
git status
```

Если есть собственные изменения, сначала просмотри и сохрани их. При желании сделай резервную копию SQLite через SQLite backup (из активного окружения):

```bash
source .venv/bin/activate
python -c 'import sqlite3; s=sqlite3.connect("data/stagehunter.db"); d=sqlite3.connect("data/stagehunter.backup.db"); s.backup(d); d.close(); s.close()'
```

Если файл patch в Downloads (измени путь на фактический):

```bash
git apply --check ~/Downloads/StageHunter-AI-v0.0.2.patch
git apply ~/Downloads/StageHunter-AI-v0.0.2.patch
git status
```

Выполняй вторую команду только если первая завершилась без ошибок. Если проверка не прошла, пришли вывод; не применяй принудительно. Схема SQLite не менялась. В архиве и патче нет базы, ключей, .venv и локального config/search.local.toml.

```bash
source .venv/bin/activate
python -m pip install .
python -m unittest discover -s tests -v
python -m app boards
```

Ожидаем 59 пройденных тестов и 13 компаний, если ты не меняла оригинальные настройки. Если у тебя уже есть local.toml, новый список автоматически добавится, а личные настройки останутся. Старый список ключевых слов сохраняется; при необходимости сравни его с обновлённым example.

## 2. Проверить новую интеграцию

```bash
python -m app collect --source ashby --board doctolib
python -m app collect --source ashby
python -m app collect --source lever
python -m app list --limit 100
python -m app list --impact
python -m app list --review
python -m app duplicates
python -m app runs
```

Сначала проверяем один board Doctolib. Потом остальные. В базе уже есть результаты старой версии, поэтому существующие объявления должны обновиться, а не заново получить новые ID. Число найденных и количество прошедших фильтрацию зависит от текущих вакансий.

- list --impact показывает совпавшие стажировки в организациях/направлениях с заданной тематической меткой.
- list --review показывает то, что мы не можем уверенно классифицировать: например, коммуникационная стажировка, где встречается AI.
- duplicates показывает похожие вакансии для ручной проверки. Даже если три объявления Theodo имеют одинаковое название, мы ничего не объединяем автоматически.
- show ID показывает полный сохранённый текст и заметку о возможном образовательном требовании. Это пока НЕ проверка соответствия École 42.

## 3. Adzuna (необязательно, требует личного API-ключа)

После регистрации в https://developer.adzuna.com/ изучи лимиты и правила использования. В файле config/search.local.toml измени секцию [adzuna]: enabled = true. В новой example-конфигурации предлагаются шесть поисковых запросов с одной страницей каждый; копируй только нужную секцию, а не весь локальный файл.

Для ввода ключей в Bash без их сохранения в истории команд:

```bash
bash
source .venv/bin/activate
read -r -p "Adzuna App ID: " ADZUNA_APP_ID
read -r -s -p "Adzuna App Key: " ADZUNA_APP_KEY
echo
export ADZUNA_APP_ID ADZUNA_APP_KEY
python -m app collect --source adzuna
```

Вводи реальные значения локально. Не присылай ключи в чат и не сохраняй в Git. Adzuna даёт только фрагмент описания и поиск по нескольким ключевым словам; отсутствие вакансии в очередном ответе не означает её закрытие.

## 4. Закоммитить обновление

```bash
git diff --stat
git status
git add .
git status
git commit -m "feat: expand job sources and improve internship screening"
git push
```

Проверь, что личная конфигурация, база, резервная копия, виртуальное окружение и ключи не попали в git status. Не коммить patch, если скачала его прямо в корень проекта.

## Следующий этап
После реальной проверки Ashby и Adzuna: подготовка приватного профиля кандидата и AI Matching Engine. Пока наша фильтрация намеренно детерминированная, не оценивает вероятность найма и не заключает, что Common Core приравнен к конкретному диплому.
