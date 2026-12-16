import itertools
import json

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from examples import ROOT, files

from . import catalog, classes, imports, queries
from .db import Invalid, get, now, one, rows
from .scheduling import DAY, STATUS, book, change_status, slots, suggestions
from .validation import day, number

web = Blueprint("web", __name__)
MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
WEEK = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


@web.app_template_filter()
def pretty(d):
    return f"{d.day} {MONTHS[d.month - 1]}"


@web.app_template_filter()
def money(value):
    return f"{value // 100:,}".replace(",", " ") + f",{value % 100:02}"


@web.app_template_filter()
def short(name):
    parts = name.split()
    return parts[0] + " " + " ".join(p[0] + "." for p in parts[1:])


@web.app_template_filter()
def initials(name):
    return "".join(p[0].upper() for p in name.split()[:2])


@web.app_context_processor
def common():
    docs = rows("SELECT * FROM doctors ORDER BY active DESC,id")
    key = request.args.get("doctor", type=int)
    chosen = next((d for d in docs if d["id"] == key), docs[0] if docs else None)
    return {
        "doctors": docs,
        "doctor": chosen,
        "today": now().date(),
        "current": now(),
        "status_names": STATUS,
        "weekdays": WEEK,
        "catalogs": catalog.CATALOG,
        "errors": {},
        "selected": now().date(),
        "timedelta_day": DAY,
    }


@web.app_errorhandler(Invalid)
def invalid(error):
    return render_template("error.html", message=str(error)), 400


@web.app_errorhandler(400)
@web.app_errorhandler(404)
@web.app_errorhandler(413)
def fail(error):
    if error.code == 413 and request.endpoint == "web.sync":
        return sync(upload_error="Размер CSV не должен превышать 2 МБ."), 413
    message = {404: "Страница не найдена.", 413: "Слишком большой запрос."}
    return render_template(
        "error.html", message=message.get(error.code, error.description)
    ), error.code


def selection():
    selected = day(request.args["date"]) if request.args.get("date") else now().date()
    if request.args.get("doctor"):
        return get("doctors", number(request.args, "doctor"), "doctor"), selected
    return one("SELECT * FROM doctors ORDER BY active DESC,id LIMIT 1"), selected


def latest(key):
    return one(
        "SELECT * FROM imports WHERE doctor=? AND error IS NULL ORDER BY id DESC LIMIT 1", key
    )


@web.get("/")
def overview():
    doctor, d = selection()
    if not doctor:
        return render_template("empty.html")
    key = doctor["id"]
    query = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    all_dates = request.args.get("scope") == "all"
    items = queries.visits(key, None if all_dates else d, query=query, status=status)
    if "csv" in request.args:
        return queries.export(items)
    monday = d - DAY * d.weekday()
    week = queries.week_counts(key, monday)
    return render_template(
        "overview.html",
        doctor=doctor,
        selected=d,
        appointments=items,
        conflicts=queries.visits(key, conflicts=True),
        last=latest(key),
        week=week,
        count=week[d.weekday()],
        monday=monday,
        query=query,
        status=status,
        all_dates=all_dates,
    )


@web.get("/calendar")
def calendar():
    doctor, d = selection()
    if not doctor:
        return render_template("empty.html")
    days = 7 if request.args.get("mode") == "week" else 1
    first = d - DAY * d.weekday() if days == 7 else d
    appointments = queries.visits(doctor["id"], first, days)
    if "csv" in request.args:
        return queries.export(appointments)
    return render_template(
        "calendar.html",
        selected=d,
        days=days,
        first=first,
        events=queries.events(doctor, first, days, appointments),
    )


@web.route("/lessons", methods=["GET", "POST"])
def lessons():
    doctor, selected = selection()
    if not doctor:
        return render_template("empty.html")
    key = doctor["id"]
    form = {"date": selected, "start": "09:00", "end": "10:30"}
    errors = {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            target, action = classes.save(key, form)
            flash(action + ".")
            return redirect(url_for(".lessons", doctor=key, date=target))
        except Invalid as error:
            errors[error.field] = str(error)
    elif "edit" in request.args:
        item = classes.manual(key, number(request.args, "edit"))
        selected = item["start"].date()
        form.update(
            lesson=item["id"],
            date=selected,
            start=item["start"].strftime("%H:%M"),
            end=item["end"].strftime("%H:%M"),
            subject=item["subject"],
            location=item["location"],
        )
    month = classes.month(doctor, selected)
    daily = month["events"][selected]
    warnings = any(
        current["start"] < previous["end"] for previous, current in itertools.pairwise(daily)
    )
    return render_template(
        "lessons.html",
        doctor=doctor,
        selected=selected,
        month=month,
        daily=daily,
        overlap=warnings,
        form=form,
        errors=errors,
        conflicts=queries.visits(key, conflicts=True),
        show_form=bool(errors or form.get("lesson") or "add" in request.args),
    )


@web.get("/conflicts")
def conflicts():
    doctor, d = selection()
    items = queries.visits(doctor["id"], conflicts=True) if doctor else []
    if "csv" in request.args:
        return queries.export(items)
    return render_template("conflicts.html", appointments=items, selected=d)


def visit_info(key):
    result = queries.visits(key=key)
    if not result:
        abort(404)
    return result[0]


@web.route("/visit/<int:key>", methods=["GET", "POST"])
def visit(key):
    errors = {}
    if request.method == "POST":
        try:
            change_status(key, request.form.get("status"))
            flash("Статус записи обновлён.")
            return redirect(url_for(".visit", key=key))
        except Invalid as error:
            errors[error.field] = str(error)
    v = visit_info(key)
    history = rows("SELECT * FROM history WHERE kind='visits' AND target=? ORDER BY id DESC", key)
    for entry in history:
        for field in ("previous", "current"):
            entry[field] = json.loads(entry[field])
    return render_template(
        "visit.html",
        v=v,
        history=history,
        errors=errors,
        doctor=get("doctors", v["doctor"]),
        selected=v["start"].date(),
    )


def available(data, old=None):
    doctor = get("doctors", number(data, "doctor"), "doctor")
    service = get("services", number(data, "service"), "service")
    patient = number(data, "patient") if data.get("patient") else None
    d = day(data.get("date"))
    if not service["active"]:
        return []
    return [
        t.strftime("%H:%M")
        for t in slots(doctor, (old or service)["duration"], d, patient, old and old["id"])
        if not old or t != old["start"]
    ]


@web.get("/slots")
def times():
    data = request.args.to_dict()
    old = get("visits", number(data, "key")) if data.get("key") else None
    if old:
        data.update(old)
    return available(data, old)


@web.route("/new", methods=["GET", "POST"])
@web.route("/visit/<int:key>/move", methods=["GET", "POST"])
def booking(key=None):
    old = visit_info(key) if key else None
    if old and old["status"] != "planned":
        return redirect(url_for(".visit", key=key))
    errors = {}
    if request.method == "POST":
        try:
            visit_id = book(request.form, key)
            flash("Запись перенесена." if key else "Запись создана.")
            return redirect(url_for(".visit", key=visit_id))
        except Invalid as error:
            errors[error.field] = str(error)
    docs = rows("SELECT * FROM doctors WHERE active ORDER BY id")
    services = rows("SELECT * FROM services WHERE active ORDER BY id")
    patients = rows("SELECT * FROM patients ORDER BY name")
    form = request.form.to_dict() if request.method == "POST" else request.args.to_dict()
    form.setdefault(
        "date", max(now().date(), old["start"].date() if old else now().date()).isoformat()
    )
    if old:
        form.update({k: old[k] for k in ("doctor", "patient", "service")})
    elif docs and services:
        if request.method == "GET" and not any(str(x["id"]) == form.get("doctor") for x in docs):
            form["doctor"] = docs[0]["id"]
        form.setdefault("service", services[0]["id"])
    try:
        available_slots = available(form, old)
    except Invalid:
        available_slots = []
    chosen = next((doc for doc in docs if str(doc["id"]) == str(form.get("doctor"))), None)
    return render_template(
        "booking.html",
        v=old,
        form=form,
        active_docs=docs,
        services=services,
        doctor=chosen,
        patients=patients,
        slots=available_slots,
        errors=errors,
        offers=suggestions(old) if old else [],
    )


@web.get("/catalog/<kind>")
def directory(kind):
    if kind not in catalog.CATALOG:
        abort(404)
    doctor, d = selection()
    if kind == "shifts":
        items = (
            rows("SELECT * FROM shifts WHERE doctor=? ORDER BY start", doctor["id"])
            if doctor
            else []
        )
    else:
        items = rows(f"SELECT * FROM {kind} ORDER BY id")
    return render_template("directory.html", kind=kind, items=items, selected=d)


@web.route("/catalog/<kind>/new", methods=["GET", "POST"])
@web.route("/catalog/<kind>/<int:key>", methods=["GET", "POST"])
def edit(kind, key=None):
    if kind not in catalog.CATALOG:
        abort(404)
    values = (
        get(kind, key)
        if key
        else {
            "active": 1,
            "before": 30,
            "after": 30,
            "duration": 30,
            "doctor": request.args.get("doctor", type=int),
            "date": now().date(),
            "start": "08:00",
            "end": "18:00",
        }
    )
    if key and kind == "shifts":
        values.update(
            date=values["start"].date(),
            start=values["start"].strftime("%H:%M"),
            end=values["end"].strftime("%H:%M"),
        )
    if key and kind == "services":
        values["price"] = f"{values['price'] // 100}.{values['price'] % 100:02}"
    errors = {}
    if request.method == "POST":
        values = request.form.to_dict()
        try:
            catalog.save(kind, values, key, "remove" in values)
            flash("Изменения сохранены.")
            return redirect(url_for(".directory", kind=kind, doctor=values.get("doctor")))
        except Invalid as error:
            errors[error.field] = str(error)
    return render_template("edit.html", kind=kind, key=key, form=values, errors=errors)


@web.get("/example/<filename>")
def example(filename):
    demo = one("SELECT * FROM demo")
    if filename == "template.csv":
        return send_from_directory(ROOT, filename, as_attachment=True)
    if demo and filename in files(demo["start"]):
        return send_from_directory(ROOT / f"demo-{demo['start']}", filename, as_attachment=True)
    abort(404)


SAMPLES = {
    "01-original.csv": "Исходное расписание",
    "02-moved.csv": "Перенос занятия",
    "03-deleted.csv": "Удаление занятия",
    "04-repeat.csv": "Повтор исходного",
    "05-empty.csv": "Без занятий",
    "06-invalid.csv": "С ошибкой",
}


@web.route("/import", methods=["GET", "POST"])
def sync(upload_error=None):
    doctor, d = selection()
    if not doctor:
        return render_template("empty.html")
    demo = one("SELECT * FROM demo")
    first = demo["start"] if demo and demo["start"] <= d <= demo["start"] + 13 * DAY else d
    data = {
        "since": request.args.get("since", first),
        "until": request.args.get("until", first + 13 * DAY),
        "doctor": doctor["id"],
    }
    sample_start = demo["start"] if demo else d
    changes, errors = None, {}
    if upload_error:
        errors["file"] = upload_error
    elif request.method == "POST":
        data.update(request.form.to_dict())
        try:
            if "token" in data:
                source, changes = imports.confirm(data["token"], data.get("remove") == "yes")
                if changes is None:
                    flash("Расписание синхронизировано. Проверьте текущие конфликты.")
                    return redirect(url_for(".sync", doctor=source["doctor"], date=source["since"]))
                data.update(source)
            elif "sample" in data:
                filename = data["sample"]
                if filename not in SAMPLES:
                    raise Invalid("sample", "Выберите учебный файл из списка.")
                doctor = get("doctors", number(data, "doctor"), "doctor")
                until = sample_start + 13 * DAY
                data.update(filename=filename, since=sample_start, until=until)
                payload = files(sample_start, doctor["teacher"])[filename]
                changes = imports.preview(doctor["id"], filename, sample_start, until, payload)
            else:
                file = request.files.get("file")
                if not file or not file.filename.lower().endswith(".csv"):
                    raise Invalid("file", "Выберите файл .csv.")
                data["filename"] = file.filename.replace(chr(92), "/").split("/")[-1][:255]
                payload = file.read()
                changes = imports.preview(
                    number(data, "doctor"),
                    data["filename"],
                    day(data["since"], "since"),
                    day(data["until"], "until"),
                    payload,
                )
        except Invalid as error:
            errors[error.field] = str(error)
    try:
        doctor = get("doctors", number(data, "doctor"))
    except Invalid:
        errors["doctor"] = "Выберите врача."
    key = doctor["id"]
    journal = rows("SELECT * FROM imports WHERE doctor=? ORDER BY id DESC", key)
    return render_template(
        "sync.html",
        form=data,
        doctor=doctor,
        changes=changes,
        errors=errors,
        journal=journal,
        last=latest(key),
        demo=demo,
        selected=d,
        samples=SAMPLES,
        sample_start=sample_start,
    )
