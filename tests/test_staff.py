"""Step 16 (Staff Management) tests.

Staff is the NON-doctor hospital staff: Nurse, Receptionist,
Pharmacist, Lab Technician, Ward Boy, Accountant, Cleaner,
Security, or Other. A record carries name, role, phone, shift
(Morning / Evening / Night / Rotating), department / ward label,
joining date (YYYY-MM-DD, blank means today), monthly salary in Rs
(0 = not set), status (Active / On Leave / Left) and notes. A
member who Left keeps the record for history but no longer counts
as active staff. Deleting a staff member removes only that record
— never patients, doctors, appointments or bills.

Roles: Admin manages everything (add / edit / status / delete); a
Doctor or Receptionist only views. The API tests run against the
real HTTP server (the TestServerAPI harness pattern from
test_server.py / test_laboratory.py / test_opd_ipd.py).
"""

import datetime
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from auth import AuthStore  # noqa: E402
from database import SCHEMA  # noqa: E402
from hospital import Hospital  # noqa: E402
from staff import STAFF_ROLES, STAFF_SHIFTS, STAFF_STATUSES, StaffStore  # noqa: E402

TODAY = datetime.date.today().isoformat()


class TestStaffCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()

    def test_add_defaults(self):
        member = self.h.add_staff("Sana Malik", "Nurse")
        self.assertEqual(member["id"], 1)
        self.assertEqual(member["name"], "Sana Malik")
        self.assertEqual(member["role"], "Nurse")
        self.assertEqual(member["phone"], "")
        self.assertEqual(member["shift"], "Morning")
        self.assertEqual(member["department"], "")
        self.assertEqual(member["joining_date"], TODAY)
        self.assertEqual(member["salary"], 0)
        self.assertEqual(member["status"], "Active")
        self.assertEqual(member["notes"], "")
        self.assertEqual(member["created_by"], "system")
        self.assertEqual(self.h.get_staff(1), member)
        self.assertIsNone(self.h.get_staff(99))

    def test_add_with_all_fields(self):
        member = self.h.add_staff(
            "Bilal Ahmed", "Pharmacist", phone="0300-1234567",
            shift="Night", department="Pharmacy",
            joining_date="2026-01-15", salary=45000,
            notes="Night shift in-charge", created_by="admin")
        self.assertEqual(member["phone"], "0300-1234567")
        self.assertEqual(member["shift"], "Night")
        self.assertEqual(member["department"], "Pharmacy")
        self.assertEqual(member["joining_date"], "2026-01-15")
        self.assertEqual(member["salary"], 45000)
        self.assertEqual(member["notes"], "Night shift in-charge")
        self.assertEqual(member["created_by"], "admin")

    def test_add_validations(self):
        with self.assertRaises(ValueError):
            self.h.add_staff("", "Nurse")
        with self.assertRaises(ValueError):
            self.h.add_staff("   ", "Nurse")
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Doctor")  # doctors are separate
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", shift="Afternoon")
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", joining_date="2026-13-40")
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", joining_date="15-01-2026")
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", salary=-100)
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", salary=10.5)
        with self.assertRaises(ValueError):
            self.h.add_staff("Sana", "Nurse", salary=True)

    def test_list_filters_and_search(self):
        self.h.add_staff("Sana Malik", "Nurse", shift="Morning",
                         department="ICU", notes="senior nurse")
        self.h.add_staff("Bilal Ahmed", "Pharmacist", shift="Night",
                         department="Pharmacy")
        self.h.add_staff("Ayesha Khan", "Nurse", shift="Evening",
                         department="General Ward")
        self.h.add_staff("Usman Ali", "Security", shift="Night",
                         department="Emergency")
        # Newest first.
        self.assertEqual([m["id"] for m in self.h.list_staff()],
                         [4, 3, 2, 1])
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(role="Nurse")],
            ["Ayesha Khan", "Sana Malik"])
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(shift="Night")],
            ["Usman Ali", "Bilal Ahmed"])
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(department="ICU")],
            ["Sana Malik"])
        # Search is part of the name or the notes, case-insensitive.
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(q="sana")],
            ["Sana Malik"])
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(q="SENIOR")],
            ["Sana Malik"])
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(q="khan")],
            ["Ayesha Khan"])
        self.assertEqual(self.h.list_staff(role="Cleaner"), [])
        self.assertEqual(self.h.list_staff(q="nobody"), [])

    def test_update_only_given_fields_change(self):
        member = self.h.add_staff("Sana Malik", "Nurse", shift="Morning",
                                  salary=30000)
        updated = self.h.update_staff(
            member["id"], shift="Evening", salary=35000)
        self.assertEqual(updated["shift"], "Evening")
        self.assertEqual(updated["salary"], 35000)
        # Everything else is untouched.
        self.assertEqual(updated["name"], "Sana Malik")
        self.assertEqual(updated["role"], "Nurse")
        self.assertEqual(updated["status"], "Active")
        self.assertEqual(updated["joining_date"], TODAY)
        # The ID never changes.
        self.assertEqual(updated["id"], member["id"])

    def test_update_validations(self):
        member = self.h.add_staff("Sana Malik", "Nurse")
        with self.assertRaises(ValueError):
            self.h.update_staff(999, name="Nobody")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], name="   ")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], role="Doctor")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], shift="Afternoon")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], status="Fired")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"],
                                joining_date="2026-02-30")
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], salary=-1)
        with self.assertRaises(ValueError):
            self.h.update_staff(member["id"], salary=10.5)
        # Unknown fields are ignored, not an error.
        updated = self.h.update_staff(member["id"], nickname="Sana")
        self.assertNotIn("nickname", updated)
        self.assertEqual(updated["name"], "Sana Malik")

    def test_status_changes_and_summary(self):
        self.h.add_staff("Sana Malik", "Nurse")
        self.h.add_staff("Bilal Ahmed", "Pharmacist")
        self.h.add_staff("Ayesha Khan", "Nurse")
        self.h.add_staff("Usman Ali", "Security")
        summary = self.h.staff_summary()
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["active"], 4)
        self.assertEqual(summary["on_leave"], 0)
        self.assertEqual(summary["left"], 0)
        self.assertEqual(summary["per_role"],
                         {"Nurse": 2, "Pharmacist": 1, "Security": 1})
        # On Leave: still in the total, no longer active.
        self.h.set_staff_status(2, "On Leave")
        summary = self.h.staff_summary()
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["active"], 3)
        self.assertEqual(summary["on_leave"], 1)
        self.assertEqual(summary["left"], 0)
        self.assertEqual(
            [m["name"] for m in self.h.list_staff(status="On Leave")],
            ["Bilal Ahmed"])
        # Back to Active.
        self.h.set_staff_status(2, "Active")
        self.assertEqual(self.h.get_staff(2)["status"], "Active")
        # Left: the record stays for history, but is not active.
        self.h.set_staff_status(4, "Left")
        summary = self.h.staff_summary()
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["active"], 3)
        self.assertEqual(summary["left"], 1)
        self.assertEqual(summary["per_role"]["Security"], 1)
        self.assertIsNotNone(self.h.get_staff(4))
        with self.assertRaises(ValueError):
            self.h.set_staff_status(1, "Fired")
        with self.assertRaises(ValueError):
            self.h.set_staff_status(999, "On Leave")

    def test_delete_removes_only_that_record(self):
        self.h.add_doctor("D1", "Dr. Tariq", "Cardiology", 2500)
        self.h.add_patient(101, "Ali Khan", 32, "Fever")
        token = self.h.book_appointment("D1", 101, False,
                                        "2026-11-29", "09:00")
        self.h.add_staff("Sana Malik", "Nurse")
        self.h.add_staff("Bilal Ahmed", "Pharmacist")
        removed = self.h.delete_staff(1)
        self.assertEqual(removed["name"], "Sana Malik")
        self.assertIsNone(self.h.get_staff(1))
        self.assertEqual([m["id"] for m in self.h.list_staff()], [2])
        self.assertEqual(self.h.staff_summary()["total"], 1)
        # Nothing else was touched.
        self.assertIsNotNone(self.h.patients_map.get(101))
        self.assertIsNotNone(self.h.doctors_map.get("D1"))
        self.assertIsNotNone(self.h.get_appointment("D1", token))
        self.assertIsNone(self.h.delete_staff(1))
        self.assertIsNone(self.h.delete_staff(999))

    def test_role_enforcement_in_wrappers(self):
        # Only Admin manages staff; Doctor and Receptionist only view.
        with self.assertRaises(PermissionError):
            self.h.add_staff("Sana Malik", "Nurse", user_role="Doctor")
        with self.assertRaises(PermissionError):
            self.h.add_staff("Sana Malik", "Nurse",
                             user_role="Receptionist")
        member = self.h.add_staff("Sana Malik", "Nurse")
        with self.assertRaises(PermissionError):
            self.h.update_staff(member["id"], user_role="Doctor",
                                shift="Night")
        with self.assertRaises(PermissionError):
            self.h.set_staff_status(member["id"], "On Leave",
                                    user_role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.delete_staff(member["id"], user_role="Doctor")
        # Viewing is every role.
        self.assertEqual(self.h.get_staff(member["id"])["name"],
                         "Sana Malik")
        self.assertEqual(len(self.h.list_staff()), 1)
        self.assertEqual(self.h.staff_summary()["total"], 1)

    def test_every_role_and_shift_is_accepted(self):
        for role in STAFF_ROLES:
            member = self.h.add_staff(f"Person {role}", role)
            self.assertEqual(member["role"], role)
        for shift in STAFF_SHIFTS:
            member = self.h.add_staff(f"Shift {shift}", "Cleaner",
                                      shift=shift)
            self.assertEqual(member["shift"], shift)
        for status in STAFF_STATUSES:
            member = self.h.add_staff(f"Status {status}", "Other")
            self.h.set_staff_status(member["id"], status)
            self.assertEqual(self.h.get_staff(member["id"])["status"],
                             status)


class TestStaffStoreDirect(unittest.TestCase):
    """The store on its own (no Hospital wrapper): the same rules,
    in-memory and on a file."""

    def test_store_add_and_summary(self):
        store = StaffStore()
        store.add_staff("Sana Malik", "Nurse", department="ICU")
        store.add_staff("Bilal Ahmed", "Pharmacist")
        self.assertEqual(store.summary()["total"], 2)
        self.assertEqual(store.summary()["per_role"]["Nurse"], 1)
        self.assertEqual(len(store.list_staff(q="sana")), 1)


class TestStaffPersistence(unittest.TestCase):
    def test_staff_survives_restart(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            m1 = h.add_staff("Sana Malik", "Nurse", shift="Morning",
                             department="ICU", salary=30000)
            m2 = h.add_staff("Bilal Ahmed", "Pharmacist", shift="Night")
            h.set_staff_status(m2["id"], "On Leave")
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_staff()), 2)
            loaded = h2.get_staff(m1["id"])
            self.assertEqual(loaded["name"], "Sana Malik")
            self.assertEqual(loaded["shift"], "Morning")
            self.assertEqual(loaded["salary"], 30000)
            self.assertEqual(h2.get_staff(m2["id"])["status"], "On Leave")
            self.assertEqual(h2.staff_summary()["on_leave"], 1)
            # A fresh id keeps counting after a restart.
            m3 = h2.add_staff("Ayesha Khan", "Nurse")
            self.assertEqual(m3["id"], 3)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_old_data_without_staff_table_still_loads(self):
        # A database made before Step 16 has no staff table —
        # opening it must create it and keep the old patients and
        # doctors.
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            conn = sqlite3.connect(path)
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT INTO patients(id, name, age, problem, visits,"
                " position) VALUES (101, 'Ali Khan', 30, 'Fever', 0, 0)")
            conn.execute(
                "INSERT INTO doctors(id, name, spec, fee, queue_count)"
                " VALUES ('D1', 'Dr. Tariq', 'Cardiology', 2500, 0)")
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('initialized', '1')")
            conn.commit()
            conn.close()
            h = Hospital(db_path=path)
            self.assertIsNotNone(h.patients_map.get(101))
            self.assertIsNotNone(h.doctors_map.get("D1"))
            self.assertEqual(h.list_staff(), [])
            self.assertEqual(h.staff_summary()["total"], 0)
            member = h.add_staff("Sana Malik", "Nurse")
            self.assertEqual(member["id"], 1)
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestStaffAPI(unittest.TestCase):
    """Step 16 over HTTP: add / list / get / edit / delete staff,
    filters, the summary, reports, and role rules."""

    @classmethod
    def setUpClass(cls) -> None:
        server.hospital = Hospital()
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server.HospitalRequestHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()
        fd, cls.auth_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(cls.auth_db)
        server.auth_store = AuthStore(cls.auth_db)
        server.auth_store.create_user("recep", "recep123", "Receptionist")
        server.auth_store.create_user("doc1", "doc123", "Doctor", "D1")
        cls.cookie = cls._login("admin", "admin123")
        cls.recep_cookie = cls._login("recep", "recep123")
        cls.doc1_cookie = cls._login("doc1", "doc123")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        if os.path.exists(cls.auth_db):
            os.remove(cls.auth_db)

    @classmethod
    def _login(cls, username: str, password: str) -> str:
        url = f"http://127.0.0.1:{cls.port}/api/login"
        data = json.dumps({"username": username,
                           "password": password}).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(req) as resp:
                cookie = resp.headers.get("Set-Cookie", "") or ""
                return cookie.split(";")[0] if cookie else ""
        except urllib.error.HTTPError:
            return ""

    def setUp(self) -> None:
        server.hospital = Hospital()

    def _request(self, method: str, path: str, body: dict | None = None,
                 cookie: str | None = None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if cookie is None:
            cookie = self.cookie
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def _add(self, name="Sana Malik", role="Nurse", cookie=None, **extra):
        body = {"name": name, "role": role}
        body.update(extra)
        return self._request("POST", "/api/staff", body, cookie=cookie)

    def test_add_list_and_get(self):
        status, payload = self._add(
            shift="Evening", department="ICU", salary=30000,
            phone="0300-1234567", notes="senior nurse")
        self.assertEqual(status, 200)
        member = payload["staff"]
        self.assertEqual(member["id"], 1)
        self.assertEqual(member["status"], "Active")
        self.assertEqual(member["joining_date"], TODAY)
        self.assertEqual(member["salary"], 30000)
        self.assertEqual(member["phone"], "0300-1234567")
        # One member, by id and in the list — plus the summary.
        status, payload = self._request("GET", "/api/staff/1")
        self.assertEqual(status, 200)
        self.assertEqual(payload["staff"]["name"], "Sana Malik")
        status, payload = self._request("GET", "/api/staff")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["staff"]), 1)
        self.assertEqual(payload["summary"]["total"], 1)
        self.assertEqual(payload["summary"]["active"], 1)
        self.assertEqual(payload["summary"]["per_role"], {"Nurse": 1})

    def test_add_errors(self):
        # No login at all: 401.
        status, payload = self._add(cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request("GET", "/api/staff", cookie="")
        self.assertEqual(status, 401)
        # Empty name: 400; bad role / shift / date / salary: 400.
        status, payload = self._add(name="   ")
        self.assertEqual(status, 400)
        status, payload = self._add(role="Doctor")
        self.assertEqual(status, 400)
        status, payload = self._add(shift="Afternoon")
        self.assertEqual(status, 400)
        status, payload = self._add(joining_date="2026-13-40")
        self.assertEqual(status, 400)
        status, payload = self._add(salary=-100)
        self.assertEqual(status, 400)
        status, payload = self._add(salary=10.5)
        self.assertEqual(status, 400)
        # A bad filter value is a 400, too.
        status, payload = self._request("GET", "/api/staff?role=Doctor")
        self.assertEqual(status, 400)
        status, payload = self._request("GET", "/api/staff?shift=Noon")
        self.assertEqual(status, 400)
        status, payload = self._request("GET", "/api/staff?status=Fired")
        self.assertEqual(status, 400)
        # Unknown staff id: 404.
        status, payload = self._request("GET", "/api/staff/99")
        self.assertEqual(status, 404)
        status, payload = self._request("GET", "/api/staff/abc")
        self.assertEqual(status, 400)

    def test_role_rules(self):
        # A Receptionist and a Doctor may view but never add, edit
        # or delete.
        status, payload = self._add(cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._add(cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._add()
        self.assertEqual(status, 200)
        sid = payload["staff"]["id"]
        status, payload = self._request(
            "GET", "/api/staff", cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["staff"]), 1)
        status, payload = self._request(
            "GET", f"/api/staff/{sid}", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", f"/api/staff/{sid}", {"shift": "Night"},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", f"/api/staff/{sid}", cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # The record is still there.
        status, payload = self._request("GET", f"/api/staff/{sid}")
        self.assertEqual(status, 200)

    def test_edit_and_status(self):
        status, payload = self._add()
        sid = payload["staff"]["id"]
        status, payload = self._request(
            "POST", f"/api/staff/{sid}",
            {"shift": "Night", "salary": 35000, "status": "On Leave"})
        self.assertEqual(status, 200)
        member = payload["staff"]
        self.assertEqual(member["shift"], "Night")
        self.assertEqual(member["salary"], 35000)
        self.assertEqual(member["status"], "On Leave")
        # Only the given fields changed.
        self.assertEqual(member["name"], "Sana Malik")
        self.assertEqual(member["role"], "Nurse")
        # A bad value is a 400; nothing to change is a 400 too.
        status, payload = self._request(
            "POST", f"/api/staff/{sid}", {"status": "Fired"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", f"/api/staff/{sid}", {"role": "Doctor"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", f"/api/staff/{sid}", {"salary": -5})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", f"/api/staff/{sid}", {})
        self.assertEqual(status, 400)
        # Unknown id: 404.
        status, payload = self._request(
            "POST", "/api/staff/99", {"shift": "Night"})
        self.assertEqual(status, 404)

    def test_delete(self):
        status, payload = self._add()
        sid = payload["staff"]["id"]
        self._add(name="Bilal Ahmed", role="Pharmacist")
        status, payload = self._request("DELETE", f"/api/staff/{sid}")
        self.assertEqual(status, 200)
        self.assertIn("Sana Malik", payload["message"])
        status, payload = self._request("GET", f"/api/staff/{sid}")
        self.assertEqual(status, 404)
        status, payload = self._request("GET", "/api/staff")
        self.assertEqual(len(payload["staff"]), 1)
        self.assertEqual(payload["summary"]["total"], 1)
        # Deleting again (or an unknown id) is a 404.
        status, payload = self._request("DELETE", f"/api/staff/{sid}")
        self.assertEqual(status, 404)
        status, payload = self._request("DELETE", "/api/staff/99")
        self.assertEqual(status, 404)

    def test_filters(self):
        self._add(name="Sana Malik", role="Nurse", shift="Morning",
                  department="ICU")
        self._add(name="Bilal Ahmed", role="Pharmacist", shift="Night",
                  department="Pharmacy")
        self._add(name="Ayesha Khan", role="Nurse", shift="Evening",
                  department="General Ward")
        status, payload = self._request("GET", "/api/staff?role=Nurse")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["staff"]), 2)
        status, payload = self._request("GET", "/api/staff?shift=Night")
        self.assertEqual(len(payload["staff"]), 1)
        self.assertEqual(payload["staff"][0]["name"], "Bilal Ahmed")
        status, payload = self._request(
            "GET", "/api/staff?department=ICU")
        self.assertEqual(len(payload["staff"]), 1)
        status, payload = self._request("GET", "/api/staff?q=khan")
        self.assertEqual(len(payload["staff"]), 1)
        status, payload = self._request(
            "GET", "/api/staff?role=Nurse&shift=Evening")
        self.assertEqual(len(payload["staff"]), 1)
        # A member who Left still lists under status=Left, and no
        # longer counts as active.
        status, payload = self._request("GET", "/api/staff")
        sid = [m for m in payload["staff"]
               if m["name"] == "Bilal Ahmed"][0]["id"]
        self._request("POST", f"/api/staff/{sid}", {"status": "Left"})
        status, payload = self._request("GET", "/api/staff?status=Left")
        self.assertEqual(len(payload["staff"]), 1)
        status, payload = self._request("GET", "/api/staff")
        self.assertEqual(payload["summary"]["active"], 2)
        self.assertEqual(payload["summary"]["left"], 1)

    def test_reports_carry_staff_block(self):
        self._add(name="Sana Malik", role="Nurse")
        self._add(name="Bilal Ahmed", role="Pharmacist")
        status, payload = self._request(
            "GET", f"/api/reports/analytics?period=daily&date={TODAY}")
        self.assertEqual(status, 200)
        staff = payload["report"]["staff"]
        self.assertEqual(staff["total"], 2)
        self.assertEqual(staff["active"], 2)
        self.assertEqual(staff["per_role"],
                         {"Nurse": 1, "Pharmacist": 1})
        # The CSV and PDF exports carry the same staff block.
        url = (f"http://127.0.0.1:{self.port}/api/reports/analytics.csv"
               f"?period=daily&date={TODAY}")
        req = urllib.request.Request(
            url, headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as resp:
            csv_text = resp.read().decode("utf-8")
        self.assertIn("Staff", csv_text)
        self.assertIn("Total staff", csv_text)
        self.assertIn("Staff — Nurse", csv_text)


if __name__ == "__main__":
    unittest.main()
