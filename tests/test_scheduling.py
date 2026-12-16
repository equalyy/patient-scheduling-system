import csv
import io
import json
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from clinic import catalog, create_app, demo, imports, queries
from clinic.db import Invalid, get, one, rows
from clinic.scheduling import (
    DAY,
    OUTSIDE,
    UNIVERSITY,
    book,
    change_status,
    merge,
    overlaps,
    slots,
    suggestions,
)
from clinic.validation import moment
from examples import ROOT, files

D = date(2027, 3, 15)
BASE = "L001,T001,2027-03-15,10:00,11:30,Семинар,Корпус 1"
NEW = "L002,T001,2027-03-15,14:00,15:00,Лекция,Корпус 2"


def payload(*lines):
    return ("\n".join((imports.HEADER, *lines)) + "\n").encode()


def doctor_data(index=1, **changes):
    return dict(
        {
            "name": f"Врач {index}",
            "specialty": "Терапевт",
            "teacher": f"T00{index}",
            "before": 30,
            "after": 30,
            "active": "1",
        },
        **changes,
    )


def shift(start="08:00", end="18:00", key=1, d=D):
    return {"doctor": key, "date": str(d), "start": start, "end": end}


def appointment(start="14:00", doctor=1, patient=1, service=1, d=D):
    return {
        "doctor": doctor,
        "patient": patient,
        "service": service,
        "date": str(d),
        "start": start,
    }


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clock = datetime(2027, 3, 14, 8)
        self.config = {
            "TESTING": True,
            "DATABASE": Path(temp.name) / "test.sqlite",
            "CLOCK": lambda: self.clock,
        }
        self.app = create_app(self.config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)


class SchedulingTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        for i in (1, 2):
            catalog.save("doctors", doctor_data(i))
            catalog.save("patients", {"name": f"Пациент {i}", "phone": f"+7 (000) 000-00-0{i}"})
            catalog.save(
                "services",
                {"name": f"Услуга {i}", "price": "1200,05", "duration": 30 * i, "active": "1"},
            )
            catalog.save("shifts", shift(key=i))

    def preview(self, *lines, key=1, first=D, until=D):
        return imports.preview(key, "test.csv", first, until, payload(*lines))

    def sync(self, *lines, **kwargs):
        changes = self.preview(*lines, **kwargs)
        self.assertFalse(changes["errors"])
        self.assertIsNone(imports.confirm(changes["token"], True)[1])
        return changes

    def times(self, length=30, d=D):
        return slots(get("doctors", 1), length, d)

    def test_reserve_and_full_duration(self):
        self.sync(BASE)
        for t in ("09:00", "12:00", "17:30"):
            self.assertIn(moment(D, t), self.times())
        for t in ("09:15", "09:30", "11:45"):
            self.assertNotIn(moment(D, t), self.times())
        self.assertNotIn(moment(D, "17:30"), self.times(60))
        book(appointment("09:00"))
        with self.assertRaises(Invalid):
            book(appointment("09:15"))
        book(appointment("12:00"))
        self.clock = moment(D, "16:01")
        self.assertEqual(self.times()[0], moment(D, "16:15"))

    def test_repeat_is_idempotent(self):
        self.sync(BASE)
        key = book(appointment())
        self.sync(BASE, NEW)
        changes = self.sync(BASE, NEW)
        self.assertFalse(any(changes[k] for k in ("added", "removed", "changed", "conflicts")))
        self.assertEqual(len(rows("SELECT * FROM lessons")), 2)
        self.assertEqual(
            one("SELECT result FROM imports ORDER BY id DESC")["result"], "Без изменений"
        )
        self.assertEqual(
            len(rows("SELECT * FROM history WHERE kind='visits' AND target=?", key)), 2
        )

    def test_conflict_move_history_and_rollback(self):
        self.sync(BASE)
        key = book(appointment())
        old = get("visits", key)
        change = self.sync(BASE, NEW)
        self.assertEqual([x["id"] for x in change["conflicts"]], [key])
        self.assertEqual(get("visits", key), {**old, "conflict": UNIVERSITY})
        self.assertEqual(len(suggestions(get("visits", key))), 3)
        with self.assertRaises(Invalid):
            book(appointment("11:00"), key)
        self.assertEqual(get("visits", key)["start"], old["start"])
        book(appointment("16:00"), key)
        self.assertFalse(queries.visits(conflicts=True))
        log = one("SELECT * FROM history WHERE action='Запись перенесена'")
        self.assertEqual(json.loads(log["previous"])["start"], "2027-03-15 14:00:00")
        self.assertEqual(json.loads(log["current"])["start"], "2027-03-15 16:00:00")
        self.assertTrue(one("SELECT * FROM history WHERE action='Конфликт устранён'"))

    def test_snapshot_scope_and_deletion_consent(self):
        self.sync(BASE, NEW)
        self.sync(BASE.replace("T001", "T002"), key=2)
        self.sync(
            BASE.replace("L001", "L003").replace("03-15", "03-16"), first=D + DAY, until=D + DAY
        )
        changes = self.preview()
        self.assertEqual(len(changes["removed"]), 2)
        self.assertTrue(imports.confirm(changes["token"], False)[1]["need_remove"])
        self.assertEqual(len(rows("SELECT * FROM lessons WHERE active")), 4)
        imports.confirm(changes["token"], True)
        self.assertEqual(len(rows("SELECT * FROM lessons WHERE active")), 2)
        self.assertIn(moment(D, "10:00"), self.times())
        self.assertFalse(self.sync(BASE)["changed"])
        self.assertEqual(len(rows("SELECT * FROM lessons")), 4)

    def test_whole_file_rejected(self):
        self.sync(NEW)
        before = rows("SELECT * FROM lessons")
        key = book(appointment("08:00"))
        for bad in (
            BASE.replace("11:30", "08:00"),
            BASE.replace("T001", "T002"),
            BASE.replace("03-15", "02-30"),
            BASE.replace("10:00", "9:00"),
            BASE.replace("03-15", "03-16"),
            BASE.replace("Семинар", ""),
            NEW,
            "a,b,c",
            BASE.replace("10:00", "25:00"),
        ):
            with self.subTest(bad=bad):
                changes = self.preview(NEW, bad)
                self.assertIn("Строка 3", changes["errors"][0])
                self.assertNotIn("token", changes)
        self.assertEqual(before, rows("SELECT * FROM lessons"))
        self.assertEqual(get("visits", key)["status"], "planned")
        self.assertEqual(one("SELECT result FROM imports ORDER BY id DESC")["result"], "Ошибка")

    def test_limits_and_encoding(self):
        for raw in (b"\xff", b"", b"a" * (imports.LIMIT + 1), payload(*([BASE] * 5001))):
            self.assertTrue(imports.parse(raw, get("doctors", 1), D, D)[1])
        self.sync(BASE.replace("Семинар", '"Семинар, 1"'))
        self.assertEqual(one("SELECT subject FROM lessons")["subject"], "Семинар, 1")

    def test_http_size_limit(self):
        client = self.app.test_client()
        client.get("/import")
        with client.session_transaction() as session:
            token = session["csrf"]
        for size in (imports.LIMIT + 1, 4 * 1024 * 1024):
            response = client.post(
                "/import",
                data={
                    "csrf": token,
                    "since": str(D),
                    "until": str(D),
                    "doctor": 1,
                    "file": (io.BytesIO(b"x" * size), "test.csv"),
                },
            )
            self.assertIn("превыш", response.get_data(as_text=True))
            self.assertIn("2 МБ", response.get_data(as_text=True))
            response.request.environ["wsgi.input"].close()
            response.request.close()
            response.close()
            self.assertFalse(rows("SELECT * FROM lessons"))

    def test_cross_period_move(self):
        self.sync(BASE)
        other = BASE.replace("03-15", "03-16")
        self.assertTrue(self.preview(other, first=D + DAY, until=D + DAY)["errors"])
        self.assertEqual(len(self.sync(other, until=D + DAY)["changed"]), 1)
        self.assertEqual(len(rows("SELECT * FROM lessons")), 1)

    def test_concurrent_requests(self):
        barrier = threading.Barrier(2)

        def race(patient):
            with self.app.test_client() as client:
                client.get("/new")
                with client.session_transaction() as session:
                    token = session["csrf"]
                barrier.wait(timeout=5)
                response = client.post("/new", data=dict(appointment(patient=patient), csrf=token))
                if response.status_code == 200:
                    self.assertIn("Время занято", response.get_data(as_text=True))
                return response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(race, [1, 2])), [200, 302])
        self.assertEqual(len(queries.visits()), 1)

    def test_patient_across_doctors_and_cancel(self):
        key = book(appointment())
        with self.assertRaises(Invalid):
            book(appointment("14:15", doctor=2))
        change_status(key, "cancelled")
        book(appointment("14:15", doctor=2))
        self.assertEqual(len(queries.visits()), 2)
        self.assertIn(moment(D, "14:00"), self.times())

    def test_stale_preview(self):
        first = self.preview(NEW)
        key = book(appointment())
        _, revised = imports.confirm(first["token"], True)
        self.assertTrue(revised["stale"])
        self.assertEqual(revised["conflicts"][0]["id"], key)
        self.assertFalse(rows("SELECT * FROM lessons"))
        with self.assertRaises(Invalid):
            imports.confirm(first["token"], True)
        imports.confirm(revised["token"], True)
        self.assertEqual(get("visits", key)["conflict"], UNIVERSITY)

    def test_shifts_and_reserve(self):
        key = book(appointment("09:00"))
        self.sync(BASE)
        catalog.save("doctors", doctor_data(before=45), 1)
        self.assertEqual(get("visits", key)["conflict"], UNIVERSITY)
        catalog.save("shifts", shift("09:15"), 1)
        self.assertIn(OUTSIDE, get("visits", key)["conflict"])
        catalog.save("doctors", doctor_data(before=0), 1)
        self.assertEqual(get("visits", key)["conflict"], OUTSIDE)
        with self.assertRaises(Invalid):
            catalog.save("shifts", shift("08:30", "09:30"))
        catalog.save("shifts", shift("08:00", "09:15"))
        self.assertEqual(get("visits", key)["conflict"], OUTSIDE)
        catalog.save("shifts", shift("09:30"), 1)
        catalog.save("shifts", shift("08:00", "09:30"), 3)
        self.assertFalse(get("visits", key)["conflict"])

    def test_midnight_and_overlapping_lessons(self):
        self.assertFalse(overlaps((1, 3), (3, 4)))
        self.assertEqual(merge([(1, 4), (2, 5), (7, 8)]), [(1, 5), (7, 8)])
        catalog.save("shifts", shift("00:00", "01:00", d=D + DAY))
        catalog.save("shifts", shift("23:00", "23:59"))
        late = BASE.replace("10:00,11:30", "23:30,23:55")
        self.sync(late)
        self.assertEqual(self.times(d=D + DAY), [moment(D + DAY, "00:30")])
        early = BASE.replace("03-15", "03-16").replace("10:00,11:30", "00:05,00:40")
        self.sync(early, until=D + DAY)
        self.assertNotIn(moment(D, "23:15"), self.times())
        warning = self.sync(BASE, NEW.replace("14:00,15:00", "11:00,12:30"), until=D + DAY)
        self.assertTrue(warning["warnings"])
        self.assertNotIn(moment(D, "12:15"), self.times())

    def test_snapshot_price_duration_archive(self):
        key = book(appointment())
        catalog.save(
            "services", {"name": "Повтор", "price": "3200", "duration": 60, "active": "1"}, 1
        )
        book(appointment("17:30"), key)
        saved = get("visits", key)
        self.assertEqual((saved["duration"], saved["price"]), (30, 120005))
        catalog.save("services", {"name": "Повтор", "price": "3200", "duration": 60}, 1)
        with self.assertRaises(Invalid):
            book(appointment("09:00"))
        catalog.save("doctors", doctor_data(active="0"), 1)
        with self.assertRaises(Invalid):
            book(appointment("09:00", service=2))
        self.assertEqual(saved, get("visits", key))

    def test_status_and_expiration(self):
        a = book(appointment())
        b = book(appointment("15:00"))
        for status in ("missed", "done"):
            with self.assertRaises(Invalid):
                change_status(a, status)
        self.sync(NEW)
        self.clock = moment(D, "15:30")
        self.assertFalse(queries.visits(conflicts=True))
        change_status(a, "done")
        change_status(b, "missed")
        self.sync(BASE, NEW)
        self.assertFalse(queries.visits(conflicts=True))
        with self.assertRaises(Invalid):
            change_status(a, "cancelled")
        self.assertEqual(suggestions(get("visits", b)), [])

    def test_persistence_calendar_export_and_search(self):
        self.sync(BASE)
        key = book(appointment())
        book(appointment("16:00", doctor=2, patient=2))
        catalog.save("patients", {"name": "=1+2", "phone": "+7 (000) 000-00-01"}, 1)
        with create_app(self.config).app_context():
            self.assertEqual(len(rows("SELECT * FROM lessons")), 1)
            self.assertEqual(len(rows("SELECT * FROM imports")), 1)
            self.assertTrue(one("SELECT * FROM history WHERE kind='visits' AND target=?", key))
            self.assertEqual(queries.visits(query="0000000001")[0]["id"], key)
            client = self.app.test_client()
            url = "/calendar?doctor=1&date=2027-03-15&mode=week"
            self.assertIn("=1+2", client.get(url).get_data(as_text=True))
            data = client.get(url + "&csv=1").data.decode("utf-8-sig")
            records = list(csv.reader(io.StringIO(data)))
            self.assertEqual(len(records), 2)
            self.assertEqual(records[1][3], "'=1+2")

    def test_web_preview_security(self):
        with self.app.test_client() as client:
            self.assertEqual(client.post("/new", data=appointment()).status_code, 400)
            client.get("/import")
            with client.session_transaction() as session:
                csrf = session["csrf"]
            response = client.post(
                "/import",
                data={
                    "csrf": csrf,
                    "since": str(D),
                    "until": str(D),
                    "doctor": 1,
                    "file": (
                        io.BytesIO(payload(BASE.replace("Семинар", "<script>"))),
                        "sample.csv",
                    ),
                },
            )
            text = response.get_data(as_text=True)
            self.assertIn("&lt;script&gt;", text)
            token = re.search('name="token" value="([^"]+)"', text)[1]
            response = client.post(
                "/import", data={"csrf": csrf, "token": token}, follow_redirects=True
            )
            self.assertIn("Расписание синхронизировано", response.get_data(as_text=True))
            self.assertEqual(len(rows("SELECT * FROM lessons")), 1)


class DemoTest(DatabaseTest):
    def test_examples(self):
        from unittest.mock import patch

        with patch("clinic.demo.materialize", return_value=ROOT):
            demo.seed()
            demo.seed()
        self.assertEqual(len(rows("SELECT * FROM doctors")), 3)
        self.assertEqual(len(rows("SELECT * FROM patients")), 12)
        self.assertEqual(len(rows("SELECT * FROM services")), 4)
        self.assertEqual(len(rows("SELECT * FROM imports")), 3)
        self.assertEqual(len(queries.visits(conflicts=True)), 2)
        self.assertGreaterEqual(len(queries.visits()), 15)
        self.assertFalse(
            rows("""SELECT a.id FROM visits a JOIN visits b ON a.id<b.id
                     AND a.patient=b.patient AND a.start<b.end AND b.start<a.end""")
        )
        for name, data in files(D).items():
            self.assertEqual((ROOT / name).read_text("utf8"), data.decode())
        tomorrow = self.clock.date() + DAY
        key = book(appointment(d=tomorrow))
        change = imports.preview(
            1,
            "02-moved.csv",
            self.clock.date(),
            self.clock.date() + 13 * DAY,
            files(self.clock.date())["02-moved.csv"],
        )
        self.assertEqual([x["id"] for x in change["conflicts"]], [key])
        imports.confirm(change["token"], False)
        book(appointment("16:00", d=tomorrow), key)
        self.assertFalse(get("visits", key)["conflict"])
