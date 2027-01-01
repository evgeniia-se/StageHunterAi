"""Telegram CV actions, called only after private owner authorization."""
from collections import Counter
import base64
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from app import cv, cv_ai, cv_target
from app.cv_documents import extract, pdf, portrait, MAX_FILE

GUIDE = ("📄 Моё CV\nОтправь PDF с текстом или Word (.docx, .doc) до 5 МБ в этот чат. "
         "Сначала проверь PDF, затем подтверди замену. Исходный документ проходит через Telegram. "
         "Предыдущий текст сохраняется локально.\n\n"
         "В карточке вакансии нажми «✨ Адаптировать CV». Бот подбирает локальные варианты под вакансию. Для точечных правок используется Ollama. "
         "Фрагменты и готовый файл будут видны в этом чате.")


def key(label, data):
    return [{"text": label, "callback_data": data}]


def revision(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def write(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content.encode())
    os.replace(tmp.name, path)


def run(feed, cmd, document, api, user):
    source = cv.SOURCE
    folder = source.parent
    pending = folder / "pending.txt"
    def say(text, *keys):
        api("sendMessage", chat_id=user, text=text, reply_markup={"inline_keyboard": list(keys)},
            link_preview_options={"is_disabled": True})

    photo_path = folder / "portrait.png"

    def send(text, name, caption, photo=None):
        if photo is None:
            photo = photo_path.read_bytes() if photo_path.exists() else b""
        api("sendDocument", chat_id=user, filename=name, content=pdf(text, photo), caption=caption)

    if document:
        suffix = Path(document.get("file_name", "")).suffix.lower()
        if suffix not in (".pdf", ".docx", ".doc") or not 0 < document.get("file_size", 0) <= MAX_FILE:
            return say("Пришли PDF, DOCX или DOC до 5 МБ.")
        raw = api("downloadCV", file_id=document["file_id"])
        text = extract(raw, suffix)
        photo = portrait(raw) if suffix == ".pdf" else b""
        note = "Проверь фото." if photo else "Фото не найдено. После подтверждения CV будет без фото."
        send(text, "CV-preview.pdf", "Предпросмотр. Проверь текст, контакты и ссылки. " + note, photo)
        bundle = json.dumps([text, base64.b64encode(photo).decode()])
        write(pending, bundle)
        tag = revision(bundle)
        return say("Использовать этот текст для следующих адаптаций?",
                   key("Использовать это CV", "cvuse:"+tag), key("Отменить", "cvdrop:"+tag))
    if cmd == "cv":
        keys = [key("📤 Скачать CV", "cvpdf")] if source.exists() else []
        return say(GUIDE, *keys, key("Вакансии", "jobs"))
    if re.fullmatch(r"cv(use|drop):[0-9a-f]{16}", cmd):
        if not pending.exists() or revision(pending.read_text()) != cmd.split(":")[1]:
            return say("Этот предпросмотр устарел. Отправь документ заново.")
        if cmd.startswith("cvdrop"):
            pending.unlink()
            return say("Загрузка отменена.")
        if source.exists():
            old = source.read_bytes()
            backup = folder / ("previous-" + hashlib.sha256(old).hexdigest()[:16] + ".md")
            if not backup.exists():
                os.link(source, backup)
        text, encoded = json.loads(pending.read_text())
        if encoded:
            with NamedTemporaryFile(dir=folder, delete=False) as tmp:
                tmp.write(base64.b64decode(encoded))
            os.replace(tmp.name, photo_path)
        else:
            photo_path.unlink(missing_ok=True)
        write(source, text)
        pending.unlink()
        return say("CV обновлено. Выбери вакансию.", key("Вакансии", "jobs"), key("📤 Скачать CV", "cvpdf"))
    if not source.exists():
        return say(GUIDE)
    if source.stat().st_size > 65536:
        raise ValueError
    text = source.read_text()
    if cmd == "cvpdf":
        return send(text, "CV.pdf", "Текущее CV без изменений.")
    match = re.fullmatch(r"(cvai|cvfine|cvpick|cvout):([1-9]\d{0,17})(?::([a-f0-9]{16}):([0-7]))?", cmd)
    if not match:
        return say("Открой /cv заново.")
    action, raw_id, tag, mask = match.groups()
    job_id = int(raw_id)
    feed.snapshot(include=job_id)
    job = feed.sources.get(job_id)
    if not job:
        return say("Вакансия не найдена.")
    vacancy = job["title"] + "\n" + (job["description"] or "")
    fingerprint = revision((hashlib.sha256(photo_path.read_bytes()).hexdigest() if photo_path.exists() else "") + text + "\0" + vacancy)
    draft = folder / f"draft-{job_id}.json"
    fallback = [key("📤 Скачать исходное CV", "cvpdf"), key("Порядок пунктов", "cv:"+raw_id)]
    if action == "cvai":
        targeted = cv_target.tailor(text, job, folder / "target.json")
        if targeted:
            version, focus = targeted
            send(version, f"CV-{job_id}.pdf", f"Черновик для вакансии #{job_id} · {focus}. "
                 "Заголовок, вступление, проекты и навыки подобраны по объявлению из локальных вариантов. Проверь перед отправкой.")
            return say("Исходное CV сохранено. Можно отдельно запросить точечные правки исходника в Ollama.",
                       key("Правки исходника с ИИ", f"cvfine:{job_id}"), *fallback)
    if action in ("cvai", "cvfine"):
        say("Проверяю формулировки в локальной модели. Это может занять около минуты.")
        try:
            reasons = Counter()
            edits = cv_ai.suggest(text, vacancy, reasons)
        except Exception:
            return say("Локальная модель занята, недоступна или вернула некорректный ответ. "
                       "Проверь Ollama и qwen3:0.6b. CV не изменено.", *fallback)
        explanation = ""
        if not edits:
            detail = ", ".join(f"{reason} ({count})" for reason, count in reasons.items())
            explanation = "Правок от ИИ нет. " + detail.capitalize() + "."
            edits = cv_ai.prioritize_skills(text, vacancy)
            if not edits:
                return say(explanation + " Перестановка навыков не требуется или список не распознан. CV не изменено.", *fallback)
            explanation += " Предлагаю поднять упомянутые в вакансии навыки по правилам, без ИИ."
        content = json.dumps([fingerprint, edits, explanation], ensure_ascii=False)
        write(draft, content)
        tag, mask = revision(content), "0"
    content = draft.read_text() if draft.exists() else ""
    if not tag or revision(content) != tag or json.loads(content)[0] != fingerprint:
        return say("CV, вакансия или черновик изменились. Запусти адаптацию заново.")
    bundle = json.loads(content)
    edits = bundle[1]
    mask = int(mask)
    if mask >= 1 << len(edits):
        raise ValueError
    lines = text.splitlines()
    if action == "cvout" and mask:
        for n, (i, new) in enumerate(edits):
            if mask & (1 << n):
                lines[i] = ("- " if lines[i].startswith("- ") else "") + new
        return send("\n".join(lines), f"CV-{job_id}.pdf", f"Версия для вакансии #{job_id}. Проверь перед отправкой.")
    notes = [f"Вакансия #{job_id} · Проверь факты и выбери правки. Исходник останется без изменений."]
    if len(bundle) > 2 and bundle[2]:
        notes.append(bundle[2])
    keys = []
    for n, (i, new) in enumerate(edits):
        flag = 1 << n
        notes.append(f"{n+1}. Было\n{lines[i].strip()}\nПредложение\n{new}")
        keys.append(key(("✓ Выбрано " if mask & flag else "Выбрать ") + str(n+1),
                        f"cvpick:{job_id}:{tag}:{mask ^ flag}"))
    if mask:
        keys.append(key("📤 Скачать с правками", f"cvout:{job_id}:{tag}:{mask}"))
    say("\n\n".join(notes), *keys, *fallback)
