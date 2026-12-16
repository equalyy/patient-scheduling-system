import csv
import io
import re
from collections import Counter

from flask import Response

from .db import now, rows
from .scheduling import DAY, STATUS, buffer, midnight, overlaps


def visits(doctor=None, first=None, days=1, query="", status="", conflicts=False, key=None):
    sql = """SELECT v.*, p.name AS person, p.phone, s.name AS title, d.name AS physician,
             d.active AND s.active AS available FROM visits v JOIN patients p ON p.id=v.patient
             JOIN services s ON s.id=v.service JOIN doctors d ON d.id=v.doctor WHERE 1"""
    args = []
    if doctor:
        sql += " AND v.doctor=?"
        args.append(doctor)
    if first:
        sql += " AND v.start>=? AND v.start<?"
        args.extend([midnight(first), midnight(first) + days * DAY])
    if key:
        sql += " AND v.id=?"
        args.append(key)
    if status in STATUS:
        sql += " AND v.status=?"
        args.append(status)
    current = now()
    digits = re.sub(r"\D", "", query)
    result = []
    for v in rows(sql + " ORDER BY v.start,v.id", *args):
        if v["end"] <= current or v["status"] != "planned":
            v["conflict"] = ""
        if conflicts and not v["conflict"]:
            continue
        matches_phone = digits and digits in re.sub(r"\D", "", v["phone"])
        if query and query.casefold() not in v["person"].casefold() and not matches_phone:
            continue
        result.append(v)
    return result


def week_counts(key, monday):
    counts = Counter(v["start"].date() for v in visits(key, monday, 7))
    return [counts[monday + DAY * i] for i in range(7)]


def events(doctor, first, days, appointments):
    result = {first + i * DAY: [] for i in range(days)}
    start, end = midnight(first), midnight(first) + days * DAY

    def add(a, b, kind, label, description="", visit=None):
        if a >= b:
            return
        for d, group in result.items():
            left, right = midnight(d), midnight(d) + DAY
            if overlaps((a, b), (left, right)):
                group.append(
                    {
                        "start": max(a, left),
                        "end": min(b, right),
                        "kind": kind,
                        "label": label,
                        "description": description,
                        "visit": visit,
                    }
                )

    for shift in rows(
        "SELECT * FROM shifts WHERE doctor=? AND start>=? AND start<?", doctor["id"], start, end
    ):
        add(shift["start"], shift["end"], "work", "Работа в клинике")
    for item in rows(
        """SELECT * FROM lessons WHERE doctor=? AND active AND start<? AND end>?""",
        doctor["id"],
        end + DAY,
        start - DAY,
    ):
        a, b = buffer(doctor, item)
        add(a, item["start"], "road", "Дорога в университет")
        add(
            item["start"],
            item["end"],
            "lesson",
            "Занятие",
            f"{item['subject']} · {item['location']}",
        )
        add(item["end"], b, "road", "Дорога в клинику")
    for v in appointments:
        add(v["start"], v["end"], v["status"], "Приём", v["person"], v)
    for group in result.values():
        group.sort(key=lambda event: event["start"])
    return result


def export(items):
    def safe(value):
        if value.lstrip().startswith(
            ("=", "+", "-", "@", "＝", "＋", "－", "＠")
        ) or value.startswith(("\t", "\r", "\n")):
            return "'" + value
        return value

    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(["Дата", "Время", "Врач", "Пациент", "Услуга", "Статус", "Конфликт", "Причина"])
    for v in items:
        writer.writerow(
            [
                v["start"].strftime("%Y-%m-%d"),
                f"{v['start']:%H:%M}–{v['end']:%H:%M}",
                safe(v["physician"]),
                safe(v["person"]),
                safe(v["title"]),
                STATUS[v["status"]],
                "Да" if v["conflict"] else "Нет",
                v["conflict"],
            ]
        )
    return Response(
        stream.getvalue().encode("utf-8-sig"),
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=visits.csv"},
    )
