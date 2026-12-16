import re

from .db import Invalid, audit, execute, get, one, write
from .scheduling import recalculate
from .validation import day, interval, kopecks, number, text

CATALOG = {
    "doctors": "Врачи",
    "patients": "Пациенты",
    "services": "Услуги",
    "shifts": "Рабочие интервалы",
}


def fields(kind, data, key):
    if kind == "shifts":
        doctor = get("doctors", number(data, "doctor"), "doctor")
        start, end = interval(day(data.get("date")), data.get("start"), data.get("end"))
        if one(
            """SELECT id FROM shifts WHERE doctor=? AND id!=? AND start<? AND end>?""",
            doctor["id"],
            key or 0,
            end,
            start,
        ):
            raise Invalid("start", "Время пересекается с другим рабочим интервалом.")
        return {"doctor": doctor["id"], "start": start, "end": end}
    name = text(data, "name")
    if kind == "patients":
        phone = text(data, "phone", 40)
        if (
            not re.fullmatch(r"\+?[\d ()-]+", phone)
            or not 5 <= sum(c.isdigit() for c in phone) <= 15
        ):
            raise Invalid("phone", "Укажите контактный телефон с кодом города или оператора.")
        return {"name": name, "phone": phone}
    active = int(data.get("active") == "1")
    if kind == "doctors":
        teacher = text(data, "teacher")
        if one("SELECT id FROM doctors WHERE teacher=? AND id!=?", teacher, key or 0):
            raise Invalid("teacher", "Этот идентификатор уже используется.")
        return {
            "name": name,
            "specialty": text(data, "specialty"),
            "teacher": teacher,
            "before": number(data, "before", 0, 180),
            "after": number(data, "after", 0, 180),
            "active": active,
        }
    duration = number(data, "duration", 15, 180)
    if duration % 15:
        raise Invalid("duration", "Длительность должна быть кратна 15 минутам.")
    return {
        "name": name,
        "duration": duration,
        "price": kopecks(data.get("price", "")),
        "active": active,
    }


def save(kind, data, key=None, remove=False):
    if kind not in CATALOG:
        raise Invalid("id", "Справочник не найден.")
    with write():
        old = get(kind, key) if key else {}
        if remove:
            if kind != "shifts" or not key:
                raise Invalid("id", "Удаление недоступно.")
            execute("DELETE FROM shifts WHERE id=?", key)
            new = {}
        else:
            values = fields(kind, data, key)
            if key:
                assignments = ",".join(f"{field}=?" for field in values)
                execute(f"UPDATE {kind} SET {assignments} WHERE id=?", *values.values(), key)
            else:
                placeholders = ",".join("?" for _ in values)
                key = execute(
                    f"INSERT INTO {kind}({','.join(values)}) VALUES({placeholders})",
                    *values.values(),
                ).lastrowid
            new = get(kind, key)
        audit(kind, key, "Удаление" if remove else ("Изменение" if old else "Создание"), old, new)
        if kind == "shifts":
            for doctor in {entry["doctor"] for entry in (old, new) if entry}:
                recalculate(doctor)
        if kind == "doctors":
            recalculate(key)
        return key
