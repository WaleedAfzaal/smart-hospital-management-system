"""Step 18 (Ward System) tests.

Wards give the hospital real wards with their own beds: General
Ward (1-4), Male Ward (5-6), Female Ward (7-8), Children Ward (9)
and ICU (10) on a fresh install. Every bed belongs to exactly one
ward; a ward's capacity is the count of its beds. Admissions are
ward-first (pick the ward, then a free bed in it). An occupied bed
can never be moved or removed, and a ward can only be deleted when
it has no beds at all.

Roles: Admin manages wards and beds; a Doctor or Receptionist only
views. The API tests run against the real HTTP server (the
TestServerAPI harness pattern from test_server.py / test_staff.py).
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
from hospital import Hospital  # noqa: E402
from wards import DEFAULT_WARDS, WardStore  # noqa: E402

TODAY = datetime.date.today().isoformat()


def _setup_hospital(h):
    """Two doctors + two patients, so admissions can be made."""
    h.add_doctor("D1", "Dr. Tariq", "General Medicine", 2000)
    h.add_doctor("D2", "Dr. Ayesha", "Cardiology", 2500)
    h.add_patient(101, "Ali Khan", 30, "Fever")
    h.add_patient(102, "Sara Ahmed", 25, "Typhoid")


class TestWardsCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        _setup_hospital(self.h)

    def test_default_wards_fresh_install(self):
        wards = self.h.list_wards()
        self.assertEqual(len(wards), 5)
        self.assertEqual([w["name"] for w in wards],
                         ["General Ward", "Male Ward", "Female Ward",
                          "Children Ward", "ICU"])
        self.assertEqual([[b["bed_no"] for b in w["beds"]]
                          for w in wards],
                         [[1, 2, 3, 4], [5, 6], [7, 8], [9], [10]])
        self.assertEqual(self.h.total_beds(), 10)
        self.assertEqual(len(self.h.free_beds()), 10)
        # Every bed reports its ward.
        occupancy = self.h.bed_occupancy()
        self.assertEqual(len(occupancy), 10)
        self.assertEqual(occupancy[0]["ward_name"], "General Ward")
        self.assertEqual(occupancy[4]["ward_name"], "Male Ward")
        self.assertEqual(occupancy[9]["ward_name"], "ICU")
        self.assertEqual(occupancy[0]["ward"], "—")
        self.assertTrue(occupancy[0]["free"])

    def test_add_edit_ward(self):
        ward = self.h.add_ward("Emergency Ward", notes="Near the gate")
        self.assertEqual(ward["id"], 6)
        self.assertEqual(ward["name"], "Emergency Ward")
        self.assertEqual(ward["beds"], [])
        self.assertEqual(ward["bed_count"], 0)
        self.assertEqual(self.h.total_beds(), 10)
        self.assertEqual(self.h.get_ward(6)["name"], "Emergency Ward")
        self.assertIsNone(self.h.get_ward(99))
        with self.assertRaises(ValueError):
            self.h.add_ward("")
        with self.assertRaises(ValueError):
            self.h.add_ward("  ")
        # Duplicate names are refused — 'Male' counts as 'Male Ward'.
        with self.assertRaises(ValueError):
            self.h.add_ward("Male Ward")
        with self.assertRaises(ValueError):
            self.h.add_ward("male ward")
        with self.assertRaises(ValueError):
            self.h.add_ward("Male")
        updated = self.h.update_ward(6, name="Emergency",
                                     notes="Updated notes")
        self.assertEqual(updated["name"], "Emergency")
        self.assertEqual(updated["notes"], "Updated notes")
        self.assertEqual(updated["beds"], [])
        with self.assertRaises(ValueError):
            self.h.update_ward(6, name="ICU")
        with self.assertRaises(ValueError):
            self.h.update_ward(6, name="")
        with self.assertRaises(ValueError):
            self.h.update_ward(99, name="Nope")

    def test_delete_ward_rules(self):
        # A ward with beds cannot be deleted, even when all free.
        with self.assertRaises(ValueError):
            self.h.delete_ward(1)
        empty = self.h.add_ward("Empty Ward")
        removed = self.h.delete_ward(empty["id"])
        self.assertEqual(removed["name"], "Empty Ward")
        self.assertIsNone(self.h.get_ward(empty["id"]))
        self.assertEqual(len(self.h.list_wards()), 5)
        self.assertIsNone(self.h.delete_ward(99))
        # A Doctor or Receptionist may not delete wards.
        with self.assertRaises(PermissionError):
            self.h.delete_ward(1, user_role="Doctor")

    def test_add_bed(self):
        # New beds get the next free number hospital-wide.
        self.assertEqual(self.h.add_bed_to_ward(5), 11)
        self.assertEqual(self.h.add_bed_to_ward(5), 12)
        self.assertEqual(self.h.total_beds(), 12)
        self.assertEqual(self.h.get_ward(5)["beds"], [10, 11, 12])
        self.assertEqual(self.h.wards.next_bed_no(), 13)
        # Bed numbers stay unique.
        with self.assertRaises(ValueError):
            self.h.wards.add_bed(5, bed_no=11)
        with self.assertRaises(ValueError):
            self.h.add_bed_to_ward(99)
        with self.assertRaises(PermissionError):
            self.h.add_bed_to_ward(1, user_role="Receptionist")

    def test_move_bed(self):
        moved = self.h.move_bed(9, 5)
        self.assertEqual(moved["name"], "ICU")
        self.assertEqual(self.h.get_ward(4)["beds"], [])
        self.assertEqual(self.h.get_ward(5)["beds"], [9, 10])
        self.assertEqual(self.h.wards.ward_of_bed(9)["name"], "ICU")
        with self.assertRaises(ValueError):
            self.h.move_bed(9, 5)  # already there
        with self.assertRaises(ValueError):
            self.h.move_bed(9, 99)  # no such ward
        with self.assertRaises(ValueError):
            self.h.move_bed(99, 1)  # no such bed
        with self.assertRaises(PermissionError):
            self.h.move_bed(9, 1, user_role="Doctor")

    def test_move_remove_occupied_bed_refused(self):
        self.h.admit_patient(101, "D1", 10, ward_id=5)
        with self.assertRaises(ValueError) as ctx:
            self.h.move_bed(10, 1)
        self.assertIn("Ali Khan", str(ctx.exception))
        self.assertIn("occupied", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            self.h.remove_bed(10)
        self.assertIn("Ali Khan", str(ctx.exception))
        # The bed is still where it was.
        self.assertEqual(self.h.wards.ward_of_bed(10)["name"], "ICU")
        self.assertEqual(self.h.total_beds(), 10)

    def test_remove_bed(self):
        removed = self.h.remove_bed(9)
        self.assertEqual(removed, 9)
        self.assertEqual(self.h.total_beds(), 9)
        self.assertEqual(self.h.get_ward(4)["beds"], [])
        self.assertIsNone(self.h.wards.ward_of_bed(9))
        self.assertIsNone(self.h.remove_bed(9))
        self.assertIsNone(self.h.remove_bed(99))
        # The freed number is used again by the next new bed.
        self.assertEqual(self.h.wards.next_bed_no(), 9)
        self.assertEqual(self.h.add_bed_to_ward(4), 9)
        self.assertEqual(self.h.total_beds(), 10)
        with self.assertRaises(PermissionError):
            self.h.remove_bed(9, user_role="Receptionist")

    def test_delete_ward_with_patients_refused(self):
        self.h.admit_patient(101, "D1", 10, ward_id=5)
        with self.assertRaises(ValueError) as ctx:
            self.h.delete_ward(5)
        self.assertIn("Ali Khan", str(ctx.exception))
        # After discharge the ward still has its bed, so it still
        # cannot be deleted — the bed must be moved out first.
        self.h.discharge_patient(101, reason="Recovered")
        with self.assertRaises(ValueError):
            self.h.delete_ward(5)
        self.h.move_bed(10, 1)
        removed = self.h.delete_ward(5)
        self.assertEqual(removed["name"], "ICU")

    def test_admit_ward_first(self):
        adm = self.h.admit_patient(101, "D1", 5, ward_id=2)
        self.assertEqual(adm["bed_no"], 5)
        self.assertEqual(adm["ward"], "Male Ward")
        # The bed must belong to the chosen ward.
        with self.assertRaises(ValueError) as ctx:
            self.h.admit_patient(102, "D2", 6, ward_id=1)
        self.assertIn("Male Ward", str(ctx.exception))
        with self.assertRaises(ValueError):
            self.h.admit_patient(102, "D2", 4, ward_id=99)
        # A bed that does not exist at all is refused.
        with self.assertRaises(ValueError):
            self.h.admit_patient(102, "D2", 11)
        with self.assertRaises(ValueError):
            self.h.admit_patient(102, "D2", 0)
        # The old free-text label still works when no ward_id is
        # given (backward compatibility with Step 15 callers).
        adm2 = self.h.admit_patient(102, "D2", 3, ward="Male")
        self.assertEqual(adm2["ward"], "Male")

    def test_bed_occupancy_fields(self):
        adm = self.h.admit_patient(101, "D1", 10, ward_id=5)
        beds = self.h.bed_occupancy()
        bed10 = beds[9]
        self.assertEqual(bed10["bed_no"], 10)
        self.assertEqual(bed10["patient_name"], "Ali Khan")
        self.assertEqual(bed10["ward"], "ICU")
        self.assertEqual(bed10["ward_id"], 5)
        self.assertEqual(bed10["ward_name"], "ICU")
        self.assertEqual(bed10["admission_id"], adm["id"])
        self.assertFalse(bed10["free"])
        # A bed assigned through the bed menu (no admission) keeps
        # ward "—" but still reports its real ward name.
        self.h.beds[0] = 102
        beds = self.h.bed_occupancy()
        self.assertEqual(beds[0]["ward"], "—")
        self.assertEqual(beds[0]["ward_name"], "General Ward")

    def test_wards_with_occupancy_and_summary(self):
        self.h.admit_patient(101, "D1", 1, ward_id=1)
        self.h.admit_patient(102, "D2", 10, ward_id=5)
        wards = self.h.wards_with_occupancy()
        general = wards[0]
        self.assertEqual(general["name"], "General Ward")
        self.assertEqual(general["bed_count"], 4)
        self.assertEqual(general["occupied"], 1)
        self.assertEqual(general["free"], 3)
        self.assertEqual(general["occupancy_pct"], 25.0)
        icu = wards[4]
        self.assertEqual(icu["occupied"], 1)
        self.assertEqual(icu["occupancy_pct"], 100.0)
        summary = self.h.opd_ipd_summary(TODAY, TODAY)
        self.assertEqual(summary["beds_total"], 10)
        self.assertEqual(summary["beds_occupied"], 2)
        self.assertEqual(summary["bed_occupancy_pct"], 20.0)
        self.assertEqual(len(summary["wards"]), 5)
        self.assertEqual(summary["wards"][0]["name"], "General Ward")
        self.assertEqual(summary["wards"][0]["occupied"], 1)
        self.assertEqual(summary["wards"][4]["occupied"], 1)
        # The daily report and dashboard use the same dynamic totals.
        rep = self.h.daily_report(TODAY)
        self.assertEqual(rep["beds_total"], 10)
        self.assertEqual(rep["beds_occupied"], 2)
        self.assertEqual(rep["beds_free"], 8)
        data = self.h.dashboard_data(TODAY)
        self.assertEqual(data["total_beds"], 10)
        self.assertEqual(data["available_beds"], 8)

    def test_roles(self):
        with self.assertRaises(PermissionError):
            self.h.add_ward("New", user_role="Doctor")
        with self.assertRaises(PermissionError):
            self.h.update_ward(1, user_role="Receptionist", name="X")
        with self.assertRaises(PermissionError):
            self.h.add_bed_to_ward(1, user_role="Doctor")
        with self.assertRaises(PermissionError):
            self.h.move_bed(1, 2, user_role="Receptionist")
        # Viewing is every role.
        self.assertEqual(len(self.h.list_wards()), 5)
        self.assertIsNotNone(self.h.get_ward(1))

    def test_migration_old_database(self):
        """A database made before wards existed: the old 10 beds
        are assigned to the default wards on first load, old
        admissions keep working, and a matching ward label is
        normalised to the ward's name."""
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            _setup_hospital(h)
            h.admit_patient(101, "D1", 2, ward="General")
            h.admit_patient(102, "D2", 3, ward="Male")
            h.save()
            # Wipe the ward tables, as if this database was made
            # before Step 18.
            conn = sqlite3.connect(path)
            conn.execute("DELETE FROM wards")
            conn.execute("DELETE FROM ward_beds")
            conn.commit()
            conn.close()
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_wards()), 5)
            self.assertEqual(h2.total_beds(), 10)
            self.assertEqual(h2.wards.ward_of_bed(2)["name"],
                             "General Ward")
            # Both admissions still load, beds still occupied.
            beds = h2.bed_occupancy()
            self.assertFalse(beds[1]["free"])
            self.assertEqual(beds[1]["patient_name"], "Ali Khan")
            self.assertFalse(beds[2]["free"])
            self.assertEqual(beds[2]["patient_name"], "Sara Ahmed")
            # 'General' on a General Ward bed became 'General Ward';
            # 'Male' on a General Ward bed stays 'Male'.
            adms = h2.list_ipd_admissions()
            by_patient = {a["patient_name"]: a for a in adms}
            self.assertEqual(by_patient["Ali Khan"]["ward"],
                             "General Ward")
            self.assertEqual(by_patient["Sara Ahmed"]["ward"], "Male")
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_persistence(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            _setup_hospital(h)
            h.add_ward("Emergency Ward")
            bed_no = h.add_bed_to_ward(6)
            self.assertEqual(bed_no, 11)
            h.move_bed(9, 6)
            h.admit_patient(101, "D1", 11, ward_id=6)
            h.save()
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_wards()), 6)
            self.assertEqual(h2.total_beds(), 11)
            self.assertEqual(h2.get_ward(6)["beds"], [9, 11])
            beds = h2.bed_occupancy()
            self.assertFalse(beds[10]["free"])
            self.assertEqual(beds[10]["patient_name"], "Ali Khan")
            self.assertEqual(beds[10]["ward_name"], "Emergency Ward")
            self.assertEqual(beds[8]["ward_name"], "Emergency Ward")
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestWardsAPI(unittest.TestCase):
    """Step 18 over HTTP: wards CRUD, bed add / move / remove,
    ward-first admission, bed grouping, reports, and role rules."""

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
                cookie = resp.headers.get("Set-Cookie", "")
                return cookie.split(";")[0] if cookie else ""
        except urllib.error.HTTPError:
            return ""

    def setUp(self) -> None:
        server.hospital = Hospital()
        _setup_hospital(server.hospital)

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

    def test_list_and_get_wards(self):
        status, payload = self._request("GET", "/api/wards")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["wards"]), 5)
        self.assertEqual(payload["total_beds"], 10)
        names = [w["name"] for w in payload["wards"]]
        self.assertEqual(names, ["General Ward", "Male Ward",
                                 "Female Ward", "Children Ward", "ICU"])
        self.assertEqual([b["bed_no"] for b in payload["wards"][0]["beds"]],
                         [1, 2, 3, 4])
        self.assertEqual([b["bed_no"] for b in payload["wards"][4]["beds"]],
                         [10])
        status, payload = self._request("GET", "/api/wards/2")
        self.assertEqual(status, 200)
        self.assertEqual(payload["ward"]["name"], "Male Ward")
        self.assertEqual([b["bed_no"] for b in payload["ward"]["beds"]],
                         [5, 6])
        status, payload = self._request("GET", "/api/wards/99")
        self.assertEqual(status, 404)
        status, payload = self._request("GET", "/api/wards/abc")
        self.assertEqual(status, 400)
        # 401 without login.
        status, payload = self._request("GET", "/api/wards", cookie="")
        self.assertEqual(status, 401)

    def test_add_edit_delete_ward(self):
        status, payload = self._request(
            "POST", "/api/wards",
            {"name": "Emergency Ward", "notes": "Near the gate"})
        self.assertEqual(status, 200)
        wid = payload["ward"]["id"]
        self.assertEqual(payload["ward"]["beds"], [])
        status, payload = self._request("GET", "/api/wards")
        self.assertEqual(len(payload["wards"]), 6)
        # Duplicate / empty name: 400.
        status, payload = self._request(
            "POST", "/api/wards", {"name": "Male"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/wards", {"name": "   "})
        self.assertEqual(status, 400)
        # Edit.
        status, payload = self._request(
            "POST", f"/api/wards/{wid}", {"name": "Emergency"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ward"]["name"], "Emergency")
        status, payload = self._request(
            "POST", f"/api/wards/{wid}", {"name": "ICU"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/wards/99", {"name": "Nope"})
        self.assertEqual(status, 404)
        # Delete the empty ward; a ward with beds refuses.
        status, payload = self._request("DELETE", f"/api/wards/{wid}")
        self.assertEqual(status, 200)
        status, payload = self._request("DELETE", "/api/wards/1")
        self.assertEqual(status, 400)
        status, payload = self._request("DELETE", "/api/wards/99")
        self.assertEqual(status, 404)

    def test_add_move_remove_bed(self):
        status, payload = self._request("POST", "/api/wards/5/beds", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["bed_no"], 11)
        status, payload = self._request("GET", "/api/wards/5")
        self.assertEqual([b["bed_no"] for b in payload["ward"]["beds"]],
                         [10, 11])
        # Move a free bed to another ward.
        status, payload = self._request(
            "POST", "/api/wards/5/beds/11/move", {"to_ward_id": 1})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ward"]["name"], "General Ward")
        status, payload = self._request("GET", "/api/wards/1")
        self.assertEqual([b["bed_no"] for b in payload["ward"]["beds"]],
                         [1, 2, 3, 4, 11])
        # Move to an unknown ward: 404; move a bed that does not
        # exist: 400.
        status, payload = self._request(
            "POST", "/api/wards/1/beds/11/move", {"to_ward_id": 99})
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/wards/1/beds/99/move", {"to_ward_id": 2})
        self.assertEqual(status, 400)
        # Remove the free bed again.
        status, payload = self._request(
            "DELETE", "/api/wards/1/beds/11")
        self.assertEqual(status, 200)
        status, payload = self._request("GET", "/api/wards")
        self.assertEqual(payload["total_beds"], 10)
        status, payload = self._request(
            "DELETE", "/api/wards/1/beds/99")
        self.assertEqual(status, 404)

    def test_occupied_bed_cannot_move_or_remove(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 10,
             "ward_id": 5})
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", "/api/wards/5/beds/10/move", {"to_ward_id": 1})
        self.assertEqual(status, 400)
        self.assertIn("Ali Khan", payload["error"])
        status, payload = self._request(
            "DELETE", "/api/wards/5/beds/10")
        self.assertEqual(status, 400)
        self.assertIn("Ali Khan", payload["error"])
        # And the ward with that patient cannot be deleted either.
        status, payload = self._request("DELETE", "/api/wards/5")
        self.assertEqual(status, 400)
        self.assertIn("Ali Khan", payload["error"])

    def test_admit_ward_first_over_http(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 5,
             "ward_id": 2})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["ward"], "Male Ward")
        # Bed 6 is in Male Ward too, but ward_id 1 says General.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 6,
             "ward_id": 1})
        self.assertEqual(status, 400)
        self.assertIn("Male Ward", payload["error"])
        # Unknown ward: 404; unknown bed: 400.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 6,
             "ward_id": 99})
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 99})
        self.assertEqual(status, 400)
        # The old label-only admit still works.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 6,
             "ward": "Male"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["ward"], "Male")

    def test_beds_grouped_by_ward(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 10,
             "ward_id": 5})
        self.assertEqual(status, 200)
        status, payload = self._request("GET", "/api/ipd/beds")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 10)
        self.assertEqual(payload["occupied"], 1)
        self.assertEqual(len(payload["wards"]), 5)
        icu = payload["wards"][4]
        self.assertEqual(icu["name"], "ICU")
        self.assertEqual(icu["bed_count"], 1)
        self.assertEqual(icu["occupied"], 1)
        self.assertEqual(icu["free"], 0)
        self.assertEqual(icu["occupancy_pct"], 100.0)
        self.assertEqual(icu["beds"][0]["patient_name"], "Ali Khan")
        self.assertEqual(payload["wards"][0]["occupied"], 0)

    def test_reports_carry_ward_breakdown(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 10,
             "ward_id": 5})
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", f"/api/reports/analytics?period=daily&date={TODAY}")
        self.assertEqual(status, 200)
        block = payload["report"]["opd_ipd"]
        self.assertEqual(block["beds_total"], 10)
        self.assertEqual(block["beds_occupied"], 1)
        self.assertEqual(len(block["wards"]), 5)
        self.assertEqual(block["wards"][4]["name"], "ICU")
        self.assertEqual(block["wards"][4]["occupied"], 1)
        # The CSV export carries the per-ward lines too (raw text,
        # not JSON).
        url = (f"http://127.0.0.1:{self.port}/api/reports/analytics.csv"
               f"?period=daily&date={TODAY}")
        req = urllib.request.Request(url, headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as resp:
            csv_text = resp.read().decode("utf-8")
        self.assertIn("Ward — ICU beds occupied", csv_text)
        self.assertIn("Ward — General Ward beds occupied", csv_text)

    def test_roles(self):
        # A Doctor or Receptionist may view but never manage wards.
        status, payload = self._request(
            "GET", "/api/wards", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", "/api/wards", {"name": "New"},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", "/api/wards", {"name": "New"},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", "/api/wards/1", {"name": "Renamed"},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", "/api/wards/1", cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", "/api/wards/1/beds", {},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", "/api/wards/1/beds/1/move", {"to_ward_id": 2},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", "/api/wards/1/beds/1", cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # 401 without login for a write.
        status, payload = self._request(
            "POST", "/api/wards", {"name": "New"}, cookie="")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
