"""Local CV tailoring. Only reorder complete, single-line Markdown bullets."""
import hashlib
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from app.matching.signals import skill_mentions

SOURCE = Path("cv/master.md")
COMMAND = re.compile(r"(cv|cvsave):([1-9][0-9]{0,17})(?::([a-f0-9]{16}):([0-9]{1,3}))?")
HELP = ("Для перестановок нужны списки в cv/master.md. Начинай каждый пункт с «- » "
        "без отступа, по одному на строку. Для загрузки документа открой /cv.")


def proposals(lines, description):
    terms = set(skill_mentions(description, []))
    moves = []
    i = 0
    while i < len(lines) and len(moves) < 8:
        if not lines[i].startswith("- "):
            i += 1
            continue
        start = i
        while i < len(lines) and lines[i].startswith("- "):
            i += 1
        # A continuation or nested list could change meaning if split.
        if i - start < 2 or (i < len(lines) and lines[i].strip() and lines[i][:1].isspace()):
            continue
        scores = [[s for s in skill_mentions(line, []) if s in terms] for line in lines[start:i]]
        best = max(range(len(scores)), key=lambda n: len(scores[n]))
        if best:
            moves.append((start, start + best, scores[best]))
    return moves


def save(job_id, revision, mask, lines, moves):
    result = [line.rstrip("\r\n") for line in lines]
    endings = [line[len(body):] for body, line in zip(result, lines)]
    for n, (start, pos, _) in enumerate(moves):
        if mask & (1 << n):
            result.insert(start, result.pop(pos))
    folder = SOURCE.parent / "versions"
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / f"job-{job_id}-{revision}-{mask}.md"
    content = "".join(body + end for body, end in zip(result, endings)).encode()
    with NamedTemporaryFile(dir=folder) as tmp:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            if target.is_symlink() or target.read_bytes() != content:
                raise
    return target.name


def review(feed, match, button):
    action, raw_id, previous, selection = match.groups()
    job_id = int(raw_id)
    back = [[button("К вакансии", f"card:{job_id}")]]
    if not SOURCE.is_file():
        return HELP, back
    feed.snapshot(include=job_id)
    job = feed.sources.get(job_id)
    if not job:
        return "Вакансия не найдена.", back
    with SOURCE.open("rb") as source:
        raw = source.read(65537)
    if len(raw) > 65536 or b"\x00" in raw:
        return "Нужен текстовый Markdown до 64 КиБ.", back
    text = raw.decode("utf-8")
    lines = text.splitlines(keepends=True)
    if len(lines) > 500:
        return "Сократи резюме до 500 строк.", back
    description = job["title"] + "\n" + (job["description"] or "")
    moves = proposals(lines, description)
    revision = hashlib.sha256(raw + b"\0" + description.encode() + repr(moves).encode()).hexdigest()[:16]
    mask = int(selection or 0)
    if (previous and previous != revision) or mask >= 1 << len(moves) or (action == "cvsave" and not mask):
        return "Версия устарела. Открой адаптацию заново.", back
    if not moves:
        return "Не нашёл пунктов, которые стоит поднять по совпадениям навыков.\n" + HELP, back
    if action == "cvsave":
        name = save(job_id, revision, mask, lines, moves)
        return f"Версия сохранена на компьютере в cv/versions/{name}. Оригинал сохранён без изменений.", back
    notes = [f"CV · вакансия #{job_id}", "Выбери перестановки в master.md. Номера строк исходные. "
             "Совпадение слов не подтверждает обязательность навыка."]
    keys = []
    for n, (start, pos, skills) in enumerate(moves):
        flag = 1 << n
        notes.append(f"{n+1}. Строку {pos+1} перед {start+1} · " + ", ".join(skills[:6]))
        label = "✓ Выбрано" if mask & flag else "Выбрать"
        keys.append([button(f"{label} · {n+1}", f"cv:{job_id}:{revision}:{mask ^ flag}")])
    if mask:
        keys.append([button("Сохранить выбранное", f"cvsave:{job_id}:{revision}:{mask}")])
    return "\n".join(notes), keys + back
