"""The sample timeline is relative to first launch, never reset existing work."""

import csv
import json
from datetime import timedelta

from examples import ROOT, files, materialize

from .db import audit, execute, get, now, one, write
from .imports import apply, plan
from .scheduling import DAY, midnight
from .validation import moment


def seed():
    with write():
        demo = one("SELECT * FROM demo")
        if demo:
            return materialize(demo["start"])
        if any(
            one(f"SELECT id FROM {table} LIMIT 1") for table in ("doctors", "patients", "services")
        ):
            return None
        current = now()
        first = current.date()
        directory = materialize(first)
        execute("INSERT INTO demo VALUES (?)", first)
        people = json.loads((ROOT / "people.json").read_text("utf8"))
        for name, specialty, teacher in people["doctors"]:
            execute("INSERT INTO doctors VALUES (NULL,?,?,?,30,30,1)", name, specialty, teacher)
        for i, name in enumerate(people["patients"], 1):
            execute("INSERT INTO patients VALUES (NULL,?,?)", name, f"+7 (000) 123-45-{i:02}")
        for service in people["services"]:
            execute("INSERT INTO services VALUES (NULL,?,?,?,1)", *service)
        with (ROOT / "visits.csv").open(encoding="utf8") as handle:
            visits = list(csv.DictReader(handle))
        for key in range(1, 4):
            doctor = get("doctors", key)
            for offset in range(-6, 14):
                d = first + DAY * offset
                execute(
                    "INSERT INTO shifts VALUES (NULL,?,?,?)",
                    key,
                    moment(d, "08:00"),
                    moment(d, "18:00"),
                )
                count = [12, 6, 9, 4, 8, 5, 7][offset % 7]
                if key > 1:
                    count = min(count, 5)
                for index, row in enumerate(visits[:count]):
                    patient = (int(row["patient"]) - 1 + offset + (key - 1) * 4) % 12 + 1
                    status = "cancelled" if index == 3 else None
                    insert(
                        key, patient, int(row["service"]), moment(d, row["time"]), current, status
                    )
            if key == 1:
                # The first full import finds two visits booked before its arrival.
                for i, slot in enumerate(("12:00", "12:30")):
                    insert(key, 9 + i, 2, moment(first + 3 * DAY, slot), current)
            payload = files(first, doctor["teacher"])["01-original.csv"]
            at = current - timedelta(minutes=min(12, (current - midnight(first)).seconds // 60))
            source = {
                "doctor": key,
                "filename": "01-original.csv",
                "since": first,
                "until": first + 13 * DAY,
                "payload": payload,
            }
            apply(source, plan(doctor, first, source["until"], payload, at), at)
        return directory


def insert(doctor, patient, service, start, current, status=None):
    item = get("services", service)
    end = start + timedelta(minutes=item["duration"])
    created = min(start - DAY, current - DAY)
    key = execute(
        """INSERT INTO visits(doctor,patient,service,start,end,duration,price,status,comment)
                     VALUES (?,?,?,?,?,?,?,'planned','')""",
        doctor,
        patient,
        service,
        start,
        end,
        item["duration"],
        item["price"],
    ).lastrowid
    audit("visits", key, "Запись создана", current=get("visits", key), at=created)
    if not status and end <= current:
        status = "done"
    if status:
        execute("UPDATE visits SET status=? WHERE id=?", status, key)
        audit(
            "visits",
            key,
            "Статус изменён",
            {"status": "planned"},
            {"status": status},
            end if status == "done" else created + timedelta(hours=1),
        )
