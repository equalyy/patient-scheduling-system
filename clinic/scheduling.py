from datetime import datetime, time, timedelta

from .db import Invalid, audit, execute, get, now, rows, write
from .validation import day, moment, number, text

STEP = timedelta(minutes=15)
DAY = timedelta(days=1)
STATUS = {
    "planned": "Запланирована",
    "done": "Завершена",
    "cancelled": "Отменена",
    "missed": "Неявка",
}
UNIVERSITY = "Пересечение с университетской занятостью"
OUTSIDE = "Вне рабочего интервала"


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def merge(intervals):
    result = []
    for a, b in sorted(intervals):
        if result and a <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], b))
        else:
            result.append((a, b))
    return result


def span(row):
    return row["start"], row["end"]


def buffer(doctor, lesson):
    return (
        lesson["start"] - timedelta(minutes=doctor["before"]),
        lesson["end"] + timedelta(minutes=doctor["after"]),
    )


def midnight(d):
    return datetime.combine(d, time.min)


def slots(doctor, duration, d, patient=None, exclude=None, clock=None):
    if not doctor["active"]:
        return []
    current = clock or now()
    a, b = midnight(d), midnight(d) + DAY
    if b <= current:
        return []
    key = doctor["id"]
    shifts = rows(
        "SELECT * FROM shifts WHERE doctor=? AND start>=? AND start<? ORDER BY start", key, a, b
    )
    lessons = rows(
        """SELECT * FROM lessons WHERE doctor=? AND active
                      AND start<? AND end>?""",
        key,
        b + DAY,
        a - DAY,
    )
    visits = rows(
        """SELECT start,end FROM visits WHERE (doctor=? OR patient=?)
                     AND status!='cancelled' AND id!=? AND start<? AND end>?""",
        key,
        patient,
        exclude or 0,
        b,
        a,
    )
    busy = merge([buffer(doctor, x) for x in lessons] + list(map(span, visits)))
    length = timedelta(minutes=duration)
    free = []
    for shift in shifts:
        t = shift["start"]
        while t + length <= shift["end"]:
            if t >= current and not any(overlaps((t, t + length), x) for x in busy):
                free.append(t)
            t += STEP
    return free


def suggestions(visit):
    doctor = get("doctors", visit["doctor"])
    current = now()
    result = []
    if not get("services", visit["service"])["active"] or visit["status"] != "planned":
        return []
    for offset in range(14):
        result.extend(
            t
            for t in slots(
                doctor,
                visit["duration"],
                current.date() + DAY * offset,
                visit["patient"],
                visit["id"],
                current,
            )
            if t != visit["start"]
        )
        if len(result) >= 3:
            break
    return result[:3]


def reasons(doctor, lessons, at):
    blocked = merge(buffer(doctor, x) for x in lessons)
    shifts = list(
        map(span, rows("SELECT * FROM shifts WHERE doctor=? AND end>?", doctor["id"], at))
    )
    visits = rows(
        """SELECT v.*,p.name FROM visits v JOIN patients p ON p.id=v.patient
                     WHERE doctor=? AND status='planned' AND end>? ORDER BY start""",
        doctor["id"],
        at,
    )
    for visit in visits:
        a, b = span(visit)
        issues = []
        if not any(x <= a and b <= y for x, y in shifts):
            issues.append(OUTSIDE)
        if any(overlaps((a, b), x) for x in blocked):
            issues.append(UNIVERSITY)
        yield visit, " · ".join(issues)


def mark(visit, reason, at):
    if reason != visit["conflict"]:
        execute("UPDATE visits SET conflict=? WHERE id=?", reason, visit["id"])
        action = (
            "Конфликт устранён"
            if not reason
            else ("Причина конфликта изменилась" if visit["conflict"] else "Выявлен конфликт")
        )
        audit(
            "visits", visit["id"], action, {"conflict": visit["conflict"]}, {"conflict": reason}, at
        )


def recalculate(key, at=None):
    current = at or now()
    lessons = rows("SELECT * FROM lessons WHERE doctor=? AND active", key)
    for visit, reason in reasons(get("doctors", key), lessons, current):
        mark(visit, reason, current)


def book(data, visit_id=None):
    with write():
        current = now()
        old = get("visits", visit_id) if visit_id else None
        if old and old["status"] != "planned":
            raise Invalid("start", "Перенос возможен только для запланированной записи.")
        source = old or data
        doctor = get("doctors", number(source, "doctor"), "doctor")
        patient = get("patients", number(source, "patient"), "patient")
        service = get("services", number(source, "service"), "service")
        if not doctor["active"] or not service["active"]:
            raise Invalid("start", "Врач или услуга в архиве.")
        duration = (old or service)["duration"]
        start = moment(day(data.get("date")), data.get("start"))
        end = start + timedelta(minutes=duration)
        if old and old["start"] == start:
            raise Invalid("start", "Выберите другое время.")
        if start not in slots(doctor, duration, start.date(), patient["id"], visit_id, current):
            raise Invalid(
                "start", "Время занято или недоступно для врача или пациента. Выберите другое."
            )
        if old:
            execute("UPDATE visits SET start=?,end=? WHERE id=?", start, end, visit_id)
            audit(
                "visits",
                visit_id,
                "Запись перенесена",
                {k: old[k] for k in ("start", "end")},
                {"start": start, "end": end},
                current,
            )
            mark(old, "", current)
        else:
            visit_id = execute(
                """INSERT INTO visits
                (doctor,patient,service,start,end,duration,price,status,comment)
                VALUES (?,?,?,?,?,?,?,'planned',?)""",
                doctor["id"],
                patient["id"],
                service["id"],
                start,
                end,
                duration,
                service["price"],
                text(data, "comment", 1000, False),
            ).lastrowid
            audit("visits", visit_id, "Запись создана", current=get("visits", visit_id), at=current)
        return visit_id


def change_status(key, status):
    with write():
        current = now()
        visit = get("visits", key)
        if visit["status"] != "planned" or status not in {"done", "missed", "cancelled"}:
            raise Invalid("status", "Этот переход статуса недоступен.")
        if status != "cancelled" and visit["end"] > current:
            raise Invalid("status", "Дождитесь окончания приёма.")
        execute("UPDATE visits SET status=? WHERE id=?", status, key)
        audit("visits", key, "Статус изменён", {"status": "planned"}, {"status": status}, current)
        mark(visit, "", current)
