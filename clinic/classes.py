"""University calendar and local additions to imported timetables."""

from calendar import Calendar

from .db import Invalid, audit, execute, get, now, one, rows, write
from .scheduling import DAY, buffer, midnight, recalculate
from .validation import day, interval, number, text

MONTH_NAMES = (
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)


def month(doctor, selected):
    first = selected.replace(day=1)
    following = (first + DAY * 32).replace(day=1)
    dates = list(Calendar().itermonthdates(selected.year, selected.month))
    events = {d: [] for d in dates}
    for lesson in rows(
        """SELECT * FROM active_lessons WHERE doctor=? AND start>=? AND start<?
           ORDER BY start,end,subject""",
        doctor["id"],
        midnight(dates[0]),
        midnight(dates[-1]) + DAY,
    ):
        lesson["busy_start"], lesson["busy_end"] = buffer(doctor, lesson)
        events[lesson["start"].date()].append(lesson)
    return {
        "title": f"{MONTH_NAMES[first.month - 1]} {first.year}",
        "previous": (first - DAY).replace(day=1),
        "following": following,
        "events": events,
    }


def manual(doctor_id, key):
    lesson = one("SELECT * FROM manual_lessons WHERE id=? AND doctor=? AND active", key, doctor_id)
    if not lesson:
        raise Invalid("id", "Ручная пара не найдена у выбранного врача. Обновите календарь.")
    return lesson


def save(doctor_id, data):
    with write():
        doctor = get("doctors", doctor_id)
        at = now()
        key = number(data, "lesson") if data.get("lesson") else None
        old = manual(doctor_id, key) if key else None
        if data.get("remove"):
            if not old:
                raise Invalid("id", "Выберите пару.")
            execute("UPDATE manual_lessons SET active=0 WHERE id=?", key)
            action = "Пара удалена"
        else:
            d = day(data.get("date"))
            a, b = interval(d, data.get("start"), data.get("end"))
            subject = text(data, "subject")
            location = text(data, "location")
            if one(
                """SELECT 1 FROM active_lessons WHERE doctor=? AND start=? AND end=?
                   AND subject=? AND location=? AND (external IS NOT NULL OR id!=?)""",
                doctor_id,
                a,
                b,
                subject,
                location,
                key or 0,
            ):
                raise Invalid("start", "Такая пара уже есть в расписании врача.")
            if old:
                execute(
                    "UPDATE manual_lessons SET start=?,end=?,subject=?,location=? WHERE id=?",
                    a,
                    b,
                    subject,
                    location,
                    key,
                )
                action = "Пара изменена"
            else:
                key = execute(
                    """INSERT INTO manual_lessons(doctor,start,end,subject,location)
                       VALUES(?,?,?,?,?)""",
                    doctor["id"],
                    a,
                    b,
                    subject,
                    location,
                ).lastrowid
                action = "Пара добавлена"
        new = get("manual_lessons", key)
        audit("manual_lessons", key, action, old, new, at)
        recalculate(doctor_id, at)
        return new["start"].date(), action
