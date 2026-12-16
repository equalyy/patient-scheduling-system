import re

from clinic import catalog, classes, imports, queries
from clinic.db import Invalid, get, rows
from clinic.scheduling import DAY, UNIVERSITY, book, slots
from clinic.validation import moment
from tests.test_scheduling import (
    D,
    DatabaseTest,
    appointment,
    doctor_data,
    payload,
    shift,
)


def lesson(**overrides):
    data = {
        "date": str(D),
        "start": "14:00",
        "end": "15:30",
        "subject": "Практика",
        "location": "Корпус 3",
    }
    return data | overrides


class LessonTests(DatabaseTest):
    def setUp(self):
        super().setUp()
        for i in (1, 2):
            catalog.save("doctors", doctor_data(i))
            catalog.save("shifts", shift(key=i))
        catalog.save("patients", {"name": "Пациент", "phone": "+7 (000) 000-00-01"})
        catalog.save("services", {"name": "Приём", "price": "1200", "duration": 30, "active": "1"})
        self.client = self.app.test_client()
        self.client.get("/lessons")
        with self.client.session_transaction() as session:
            self.token = session["csrf"]

    def submit(self, url, data):
        return self.client.post(url, data=data | {"csrf": self.token}, follow_redirects=True)

    def test_calendar_booking_and_correction(self):
        key = book(appointment())
        url = f"/lessons?doctor=1&date={D}"
        page = self.submit(url, lesson()).get_data(as_text=True)
        self.assertIn("Практика", page)
        self.assertIn("13:30–16:00", page)
        self.assertIn("Текущие конфликты врача · 1", page)
        self.assertEqual(get("visits", key)["conflict"], UNIVERSITY)
        self.assertNotIn(moment(D, "13:15"), slots(get("doctors", 1), 30, D))
        self.assertIn(moment(D, "13:15"), slots(get("doctors", 2), 30, D))
        self.assertIn("Практика", self.client.get(f"/calendar?date={D}").get_data(as_text=True))
        self.assertNotIn(
            "Практика", self.client.get(f"/lessons?doctor=2&date={D}").get_data(as_text=True)
        )
        self.submit(url, lesson(lesson=1, date=str(D + DAY)))
        self.assertFalse(get("visits", key)["conflict"])
        self.assertEqual(get("manual_lessons", 1)["start"].date(), D + DAY)
        self.submit(url, {"lesson": 1, "remove": "1"})
        self.assertFalse(rows("SELECT * FROM active_lessons"))
        self.assertEqual(len(rows("SELECT * FROM history WHERE kind='manual_lessons'")), 3)

    def test_invalid_manual_and_ownership(self):
        self.assertEqual(self.client.post("/lessons", data=lesson()).status_code, 400)
        for data in (
            lesson(end="08:00"),
            lesson(date="2027-02-29"),
            lesson(subject=" "),
            lesson(location=""),
        ):
            with self.assertRaises(Invalid):
                classes.save(1, data)
        classes.save(1, lesson())
        for data in (lesson(), lesson(lesson=1, end="08:00")):
            with self.assertRaises(Invalid):
                classes.save(1, data)
        with self.assertRaises(Invalid):
            classes.save(2, {"lesson": 1, "remove": "1"})
        self.assertEqual(len(rows("SELECT * FROM active_lessons")), 1)

    def test_csv_cannot_erase_or_resolve_manual_conflict(self):
        key = book(appointment())
        classes.save(1, lesson())
        raw = payload("L1,T001,2027-03-15,15:00,16:30,Семинар,Корпус 1")
        changes = imports.preview(1, "one.csv", D, D, raw)
        self.assertTrue(changes["warnings"])
        imports.confirm(changes["token"], False)
        clear = imports.preview(1, "empty.csv", D, D, payload())
        self.assertEqual(len(clear["removed"]), 1)
        self.assertFalse(clear["resolved"])
        imports.confirm(clear["token"], True)
        self.assertEqual(get("visits", key)["conflict"], UNIVERSITY)
        self.assertEqual(len(rows("SELECT * FROM active_lessons")), 1)
        self.assertEqual(len(queries.visits(conflicts=True)), 1)
        classes.save(1, {"lesson": 1, "remove": "1"})
        self.assertFalse(get("visits", key)["conflict"])

    def test_manual_change_invalidates_preview(self):
        changes = imports.preview(1, "empty.csv", D, D, payload())
        classes.save(1, lesson())
        _, revised = imports.confirm(changes["token"], True)
        self.assertTrue(revised["stale"])
        self.assertFalse(revised["removed"])
        self.assertFalse(rows("SELECT * FROM imports"))

    def test_sample_without_file_matches_selected_doctor(self):
        form = {"doctor": 2, "sample": "01-original.csv"}
        page = self.submit(f"/import?doctor=2&date={D}", form).get_data(as_text=True)
        self.assertIn("Врач 2", page)
        self.assertIn("2027-03-15 — 2027-03-28", page)
        self.assertFalse(rows("SELECT * FROM lessons"))
        token = re.search('name="token" value="([^"]+)"', page)[1]
        self.submit("/import", {"token": token})
        self.assertEqual(len(rows("SELECT * FROM lessons WHERE doctor=2")), 14)
        self.assertFalse(rows("SELECT * FROM lessons WHERE doctor=1"))
        page = self.submit(f"/import?doctor=2&date={D}", form | {"sample": "06-invalid.csv"})
        self.assertIn("Строка 2", page.get_data(as_text=True))
        self.assertEqual(len(rows("SELECT * FROM lessons WHERE active")), 14)
