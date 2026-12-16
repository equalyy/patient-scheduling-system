"""A complete, single-doctor CSV snapshot and its optimistic confirmation."""

import csv
import hashlib
import io
import json
import secrets

from .db import Invalid, audit, execute, get, now, one, rows, write
from .scheduling import reasons, recalculate
from .validation import day, interval

HEADER = "lesson_id,teacher_id,date,start_time,end_time,subject,location"
LIMIT = 2 * 1024 * 1024
FIELDS = ("external", "doctor", "start", "end", "subject", "location")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def parse(payload, doctor, since, until):
    if len(payload) > LIMIT:
        return [], ["Файл превышает 2 МБ."]
    try:
        stream = io.StringIO(payload.decode("utf-8-sig"), newline="")
    except UnicodeDecodeError as error:
        line = payload[: error.start].count(b"\n") + 1
        return [], [f"Строка {line}: сохраните файл в UTF-8."]
    reader = csv.reader(stream, strict=True)
    records, errors, seen = [], [], set()
    line = 1
    try:
        if next(reader, None) != HEADER.split(","):
            return [], ["Строка 1: необходим заголовок из шаблона CSV."]
        line = reader.line_num + 1
        for index, record in enumerate(reader, 1):
            if index > 5000:
                errors.append(f"Строка {line}: превышен лимит в 5 000 занятий.")
                break
            try:
                if len(record) != 7:
                    raise ValueError("ожидается 7 полей с разделителем-запятой.")
                values = [s.strip() for s in record]
                for field, value in zip(HEADER.split(","), values):
                    if not value or "\0" in value:
                        raise ValueError(f"заполните поле {field}.")
                external, teacher, date, start, end, subject, location = values
                if external in seen:
                    raise ValueError("повтор lesson_id.")
                seen.add(external)
                if teacher != doctor["teacher"]:
                    raise ValueError("teacher_id не совпадает с выбранным врачом.")
                d = day(date)
                if not since <= d <= until:
                    raise ValueError("дата вне периода.")
                a, b = interval(d, start, end)
                records.append(
                    {
                        "external": external,
                        "doctor": doctor["id"],
                        "start": a,
                        "end": b,
                        "subject": subject,
                        "location": location,
                    }
                )
            except ValueError as error:
                errors.append(f"Строка {line}: {error}")
            line = reader.line_num + 1
    except csv.Error:
        errors.append(f"Строка {line}: нарушен формат CSV или слишком длинное поле.")
    return records, errors


def plan(doctor, since, until, payload, at):
    records, errors = parse(payload, doctor, since, until)
    key = doctor["id"]
    existing = {
        r["external"]: r for r in rows("SELECT * FROM lessons WHERE doctor=? ORDER BY id", key)
    }
    period = {k: v for k, v in existing.items() if since <= v["start"].date() <= until}
    incoming = {r["external"] for r in records}
    added, changed, warnings = [], [], []
    for index, item in enumerate(records, 2):
        k = item["external"]
        old = existing.get(k)
        if old and k not in period:
            errors.append(
                f"Строка {index}: для переноса {k} включите в период прежнюю дату "
                f"{old['start']:%d.%m.%Y} и новую дату."
            )
        elif not old or not old["active"]:
            added.append(item)
        elif any(item[f] != old[f] for f in FIELDS):
            changed.append((old, item))
    removed = [r for k, r in period.items() if r["active"] and k not in incoming]
    manual = rows("SELECT * FROM manual_lessons WHERE doctor=? AND active ORDER BY id", key)
    for entry in manual:
        entry["external"] = f"«{entry['subject']}» (вручную)"
    within = [r for r in manual if since <= r["start"].date() <= until]
    previous = None
    for item in sorted(records + within, key=lambda x: x["start"]):
        if previous and item["start"] < previous["end"]:
            warnings.append(f"Занятия {previous['external']} и {item['external']} пересекаются.")
        if not previous or previous["end"] < item["end"]:
            previous = item
    projected = (
        records + manual + [r for k, r in existing.items() if r["active"] and k not in period]
    )
    checks = list(reasons(doctor, projected, at))
    conflicts = [v for v, reason in checks if reason and not v["conflict"]]
    resolved = [v for v, reason in checks if not reason and v["conflict"]]
    # Include the actual appointment/shift rows, even if a change leaves counts identical.
    state = [
        doctor,
        list(existing.values()),
        manual,
        checks,
        rows("SELECT * FROM visits WHERE doctor=? ORDER BY id", key),
        rows("SELECT * FROM shifts WHERE doctor=? ORDER BY id", key),
    ]
    version = digest(json.dumps(state, default=str, sort_keys=True).encode())
    return {
        "records": records,
        "errors": errors,
        "warnings": warnings,
        "added": added,
        "changed": changed,
        "removed": removed,
        "conflicts": conflicts,
        "resolved": resolved,
        "version": version,
    }


def log(source, result, at, counts=(0, 0, 0, 0), error=None):
    key = execute(
        """INSERT INTO imports
        (doctor,filename,checksum,since,until,at,result,added,changed,removed,conflicts,error)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        source["doctor"],
        source["filename"],
        digest(source["payload"]),
        source["since"],
        source["until"],
        at,
        result,
        *counts,
        error,
    ).lastrowid
    audit("imports", key, result, current={"filename": source["filename"], "counts": counts}, at=at)
    return key


def apply(source, changes, at):
    """Called under the write lock, with a plan calculated in the same transaction."""
    if changes["errors"]:
        raise Invalid("file", changes["errors"][0])
    counts = [len(changes[f]) for f in ("added", "changed", "removed", "conflicts")]
    result = "Успешно" if any(counts[:3]) else "Без изменений"
    batch = log(source, result, at, counts)
    modified = {r["external"] for r in changes["added"] + [new for _, new in changes["changed"]]}
    for item in changes["records"]:
        key, external = item["doctor"], item["external"]
        if external not in modified:
            execute(
                "UPDATE lessons SET last_import=? WHERE doctor=? AND external=?",
                batch,
                key,
                external,
            )
            continue
        old = one("SELECT * FROM lessons WHERE doctor=? AND external=?", key, external)
        execute(
            """INSERT INTO lessons(external,doctor,start,end,subject,location,active,last_import)
            VALUES(?,?,?,?,?,?,1,?) ON CONFLICT(doctor,external) DO UPDATE SET
            start=excluded.start,end=excluded.end,subject=excluded.subject,location=excluded.location,
            active=1,last_import=excluded.last_import""",
            *(item[f] for f in FIELDS),
            batch,
        )
        new = one("SELECT * FROM lessons WHERE doctor=? AND external=?", key, external)
        audit("lessons", new["id"], "Обновление" if old else "Добавление", old, new, at)
    for old in changes["removed"]:
        execute("UPDATE lessons SET active=0,last_import=? WHERE id=?", batch, old["id"])
        audit("lessons", old["id"], "Снятие занятия", old, get("lessons", old["id"]), at)
    recalculate(source["doctor"], at)
    return batch


def preview(key, filename, since, until, payload):
    if since > until:
        raise Invalid("until", "Период заканчивается раньше начала.")
    with write():
        at = now()
        source = {
            "doctor": key,
            "filename": filename,
            "since": since,
            "until": until,
            "payload": payload,
        }
        changes = plan(get("doctors", key, "doctor"), since, until, payload, at)
        if changes["errors"]:
            log(source, "Ошибка", at, error=changes["errors"][0])
        else:
            token = secrets.token_urlsafe(24)
            execute(
                "INSERT INTO previews VALUES (?,?,?,?,?,?,?)",
                token,
                key,
                filename,
                since,
                until,
                payload,
                changes["version"],
            )
            execute(
                "DELETE FROM previews WHERE rowid NOT IN (SELECT rowid FROM previews ORDER BY rowid DESC LIMIT 8)"
            )
            changes["token"] = token
        return changes


def confirm(token, remove):
    with write():
        source = one("SELECT * FROM previews WHERE token=?", token)
        if not source:
            raise Invalid("file", "Просмотр уже использован или устарел. Загрузите файл заново.")
        at = now()
        changes = plan(
            get("doctors", source["doctor"]),
            source["since"],
            source["until"],
            source["payload"],
            at,
        )
        if changes["version"] != source["version"]:
            # Show the refreshed snapshot, and require a new explicit confirmation.
            changes["token"] = secrets.token_urlsafe(24)
            execute(
                "UPDATE previews SET version=?,token=? WHERE token=?",
                changes["version"],
                changes["token"],
                token,
            )
            changes["stale"] = True
        elif changes["removed"] and not remove:
            changes.update(token=token, need_remove=True)
        else:
            apply(source, changes, at)
            execute("DELETE FROM previews WHERE token=?", token)
            return source, None
        return source, changes
