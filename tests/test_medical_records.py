"""Step 17 (Medical Records) tests.

A clinical record entry is the doctor's own note on a patient's
case — a date (blank means today), a type (Consultation /
Diagnosis / Lab Review / Prescription Note / Follow-up /
Procedure / Other), a title and the details, optionally linked to
one appointment (APT ID) or one OPD visit. Only Admin and Doctor
add or edit them (a Doctor only for their own patients, under
their own doctor); deleting is Admin only; a Receptionist never
writes clinical records.

The patient history timeline is NOT stored — it is built by
aggregating the real data (appointments, OPD visits, IPD
admissions, lab orders + results, prescriptions, discharges,
bills, notes, clinical entries), newest first. The API tests run
against the real HTTP server (the TestServerAPI harness pattern
from test_server.py / test_staff.py / test_opd_ipd.py).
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E501

import server  # noqa: E402
from auth import AuthStore  # noqa: E402
from database import SCHEMA  # noqa: E402
from hospital import Hospital  # noqa: E402
from medical_records import RECORD_TYPES, MedicalRecordStore  # noqa: E402

TODAY = datetime.date.today().isoformat()


def _seed(h):
    """Two doctors in different departments, two patients, and one
    appointment under D1 for patient 101 (so D1 "owns" 101 and no
    one owns 102)."""
    h.add_doctor("D1", "Dr. Tariq", "Cardiology", 2500)
    h.add_doctor("D2", "Dr. Ayesha", "General Medicine", 2000)
    h.add_patient(101, "Ali Khan", 32, "Fever", phone="0300-1111111",
                  gender="Male")
    h.add_patient(102, "Fatima Noor", 28, "Cough", phone="0300-2222222",
                  gender="Female")
    token = h.book_appointment("D1", 101, appt_date=TODAY,
                               appt_time="09:00")
    apt_id = h.get_appointment("D1", token)["apt_id"]
    return token, apt_id


def _seed_full(h):
    """Patient 101 with one of EVERYTHING in the history: an
    appointment, an OPD visit, a lab order with a result, a
    prescription, a bill, an IPD admission closed by a discharge,
    a note and a clinical record entry."""
    token, apt_id = _seed(h)
    visit = h.register_opd_visit(101, "D1", "Fever for 3 days")
    h.start_opd_visit(visit["id"])
    h.complete_opd_visit(visit["id"])
    test = h.add_lab_test("Blood Sugar (Fasting)", "Blood", 500,
                          normal_range="70-110 mg/dL")
    order = h.order_lab_tests(101, [test["id"]], "D1")[0]
    h.collect_lab_order(order["id"])
    h.enter_lab_result(order["id"], "95", unit="mg/dL")
    h.create_prescription(101, "D1", [
        {"medicine": "Paracetamol", "dose": "500mg",
         "timing": "Twice a day", "duration": "5 days"}])
    h.create_bill(101, "D1", token)
    adm = h.admit_patient(101, "D1", 3, ward="Male",
                          reason="Observation")
    h.discharge_patient(101, reason="Recovered", notes="Rest at home")
    h.add_note(101, "Patient looks better today.")
    record = h.add_medical_record(
        101, "D1", "Diagnosis", "Viral fever",
        "Fever for 3 days, no complications. Rest + fluids.",
        apt_id=apt_id)
    return {"token": token, "apt_id": apt_id, "visit": visit,
            "order": order, "admission": adm, "record": record}


class TestMedicalRecordsCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token, self.apt_id = _seed(self.h)

    def test_add_defaults(self):
        record = self.h.add_medical_record(
            101, "D1", "Consultation", "First visit",
            "Patient came with fever.")
        self.assertEqual(record["id"], 1)
        self.assertEqual(record["patient_id"], 101)
        self.assertEqual(record["patient_name"], "Ali Khan")
        self.assertEqual(record["doctor_id"], "D1")
        self.assertEqual(record["doctor_name"], "Dr. Tariq")
        self.assertEqual(record["record_type"], "Consultation")
        self.assertEqual(record["title"], "First visit")
        self.assertEqual(record["details"], "Patient came with fever.")
        self.assertEqual(record["date"], TODAY)
        self.assertIsNone(record["apt_id"])
        self.assertIsNone(record["opd_visit_id"])
        self.assertEqual(record["created_by"], "system")
        self.assertEqual(self.h.get_medical_record(1), record)
        self.assertIsNone(self.h.get_medical_record(99))

    def test_add_with_all_fields_and_links(self):
        visit = self.h.register_opd_visit(101, "D1", "Fever")
        record = self.h.add_medical_record(
            101, "D1", "Diagnosis", "Viral fever",
            "Rest + fluids for 5 days.", apt_id=self.apt_id,
            opd_visit_id=visit["id"], date="2026-11-20",
            created_by="admin")
        self.assertEqual(record["apt_id"], self.apt_id)
        self.assertEqual(record["opd_visit_id"], visit["id"])
        self.assertEqual(record["date"], "2026-11-20")
        self.assertEqual(record["created_by"], "admin")

    def test_add_validations(self):
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis", "",
                                      "Some details")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "   ")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Wrong Type",
                                      "Title", "Details")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "Details",
                                      date="20-11-2026")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(999, "D1", "Diagnosis",
                                      "Title", "Details")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D9", "Diagnosis",
                                      "Title", "Details")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "Details",
                                      apt_id="APT-9999")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "Details",
                                      opd_visit_id=99)
        # An appointment / visit that belongs to another patient.
        visit = self.h.register_opd_visit(102, "D2", "Cough")
        with self.assertRaises(ValueError):
            self.h.add_medical_record(101, "D1", "Diagnosis",
                                      "Title", "Details",
                                      opd_visit_id=visit["id"])

    def test_add_roles(self):
        # A Receptionist never writes clinical records.
        with self.assertRaises(PermissionError):
            self.h.add_medical_record(101, "D1", "Diagnosis", "Title",
                                      "Details", role="Receptionist")
        # A Doctor writes for their OWN patients, under their own
        # doctor — and for no one else.
        record = self.h.add_medical_record(
            101, "D1", "Diagnosis", "Title", "Details",
            role="Doctor", user_doctor_id="D1")
        self.assertEqual(record["id"], 1)
        with self.assertRaises(PermissionError):
            self.h.add_medical_record(
                102, "D1", "Diagnosis", "Title", "Details",
                role="Doctor", user_doctor_id="D1")
        with self.assertRaises(PermissionError):
            self.h.add_medical_record(
                101, "D2", "Diagnosis", "Title", "Details",
                role="Doctor", user_doctor_id="D1")
        # A Doctor with no linked doctor may write under any doctor.
        record2 = self.h.add_medical_record(
            102, "D2", "Diagnosis", "Title", "Details",
            role="Doctor", user_doctor_id=None)
        self.assertEqual(record2["id"], 2)

    def test_list_filters_and_search(self):
        self.h.add_medical_record(101, "D1", "Diagnosis", "Viral fever",
                                  "Rest + fluids.")
        self.h.add_medical_record(101, "D1", "Follow-up", "Review visit",
                                  "Fever is down.")
        self.h.add_medical_record(102, "D2", "Diagnosis", "Common cold",
                                  "Steam inhalation.")
        rows = self.h.list_medical_records()
        self.assertEqual([r["id"] for r in rows], [3, 2, 1])
        self.assertEqual(
            len(self.h.list_medical_records(patient_id=101)), 2)
        self.assertEqual(
            len(self.h.list_medical_records(record_type="Diagnosis")), 2)
        self.assertEqual(
            len(self.h.list_medical_records(q="fever")), 2)
        self.assertEqual(
            len(self.h.list_medical_records(q="steam")), 1)
        # A Doctor only ever sees their own doctor's entries.
        rows = self.h.list_medical_records(
            role="Doctor", user_doctor_id="D1")
        self.assertEqual([r["id"] for r in rows], [2, 1])
        self.assertEqual(
            len(self.h.list_medical_records(patient_id=999)), 0)

    def test_update_and_delete(self):
        record = self.h.add_medical_record(
            101, "D1", "Diagnosis", "Viral fever", "Rest.")
        updated = self.h.update_medical_record(
            record["id"], title="Viral fever — confirmed",
            details="Rest + fluids for 5 days.")
        self.assertEqual(updated["title"], "Viral fever — confirmed")
        self.assertEqual(updated["details"], "Rest + fluids for 5 days.")
        self.assertEqual(updated["patient_id"], 101)
        self.assertEqual(updated["doctor_id"], "D1")
        self.assertEqual(updated["date"], TODAY)
        with self.assertRaises(ValueError):
            self.h.update_medical_record(record["id"], title="   ")
        with self.assertRaises(ValueError):
            self.h.update_medical_record(record["id"],
                                         record_type="Wrong")
        with self.assertRaises(ValueError):
            self.h.update_medical_record(99, title="x")
        removed = self.h.delete_medical_record(record["id"])
        self.assertEqual(removed["id"], record["id"])
        self.assertIsNone(self.h.get_medical_record(record["id"]))
        self.assertIsNone(self.h.delete_medical_record(record["id"]))
        # Deleting an entry never touches the patient or anything else.
        self.assertIn(101, self.h.patients_map)
        self.assertEqual(len(self.h.list_medical_records()), 0)

    def test_update_and_delete_roles(self):
        r1 = self.h.add_medical_record(101, "D1", "Diagnosis", "Title",
                                       "Details")
        r2 = self.h.add_medical_record(102, "D2", "Diagnosis", "Title",
                                       "Details")
        with self.assertRaises(PermissionError):
            self.h.update_medical_record(
                r1["id"], title="x", role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.delete_medical_record(r1["id"], role="Doctor")
        with self.assertRaises(PermissionError):
            self.h.delete_medical_record(r1["id"],
                                         role="Receptionist")
        # A Doctor edits only their own doctor's entries.
        self.h.update_medical_record(r1["id"], title="Mine",
                                     role="Doctor", user_doctor_id="D1")
        with self.assertRaises(PermissionError):
            self.h.update_medical_record(
                r2["id"], title="Not mine", role="Doctor",
                user_doctor_id="D1")
        removed = self.h.delete_medical_record(r1["id"], role="Admin")
        self.assertEqual(removed["id"], r1["id"])


class TestPatientHistory(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.seed = _seed_full(self.h)

    def test_timeline_has_every_kind_newest_first(self):
        items = self.h.patient_history(101)
        kinds = [it["kind"] for it in items]
        self.assertEqual(sorted(set(kinds)), sorted(
            ["appointment", "opd_visit", "ipd_admission", "lab_order",
             "prescription", "discharge", "bill", "note",
             "medical_record"]))
        self.assertEqual(len(items), 9)
        # Newest first: the (date, time) key never goes up as you
        # read down (time-less items count as latest in their day,
        # the same rule as the appointment lists).
        keys = [(it["date"] or "0000-00-00", it["time"] or "99:99")
                for it in items]
        self.assertEqual(keys, sorted(keys, reverse=True))
        # Every item carries the shape the dashboard renders.
        for it in items:
            self.assertIn("date", it)
            self.assertIn("time", it)
            self.assertIn("kind", it)
            self.assertIn("title", it)
            self.assertIn("details", it)
            self.assertIn("doctor", it)
            self.assertIn("ref_id", it)
        by_kind = {it["kind"]: it for it in items}
        self.assertIn("Blood Sugar", by_kind["lab_order"]["title"])
        self.assertIn("95", by_kind["lab_order"]["details"])
        self.assertIn("Normal", by_kind["lab_order"]["details"])
        self.assertIn("Paracetamol", by_kind["prescription"]["details"])
        self.assertIn("Recovered", by_kind["discharge"]["details"])
        self.assertIn("Bed 3", by_kind["discharge"]["details"])
        self.assertIn("Rs 2500", by_kind["bill"]["title"])
        self.assertEqual(by_kind["note"]["details"],
                         "Patient looks better today.")
        self.assertEqual(by_kind["medical_record"]["title"],
                         "Diagnosis: Viral fever")
        self.assertEqual(by_kind["medical_record"]["doctor"],
                         "Dr. Tariq")
        self.assertEqual(by_kind["appointment"]["ref_id"],
                         self.seed["apt_id"])

    def test_history_summary(self):
        summary = self.h.history_summary(101)
        self.assertEqual(summary["appointment"], 1)
        self.assertEqual(summary["opd_visit"], 1)
        self.assertEqual(summary["ipd_admission"], 1)
        self.assertEqual(summary["lab_order"], 1)
        self.assertEqual(summary["prescription"], 1)
        self.assertEqual(summary["discharge"], 1)
        self.assertEqual(summary["bill"], 1)
        self.assertEqual(summary["note"], 1)
        self.assertEqual(summary["medical_record"], 1)
        self.assertEqual(summary["total"], 9)
        # A patient with nothing has an empty history.
        self.assertEqual(self.h.patient_history(102), [])
        self.assertEqual(self.h.history_summary(102)["total"], 0)

    def test_history_roles_and_unknown_patient(self):
        with self.assertRaises(ValueError):
            self.h.patient_history(999)
        # A Doctor sees their OWN patients' history — and no one else's.
        items = self.h.patient_history(101, role="Doctor",
                                       user_doctor_id="D1")
        self.assertEqual(len(items), 9)
        with self.assertRaises(PermissionError):
            self.h.patient_history(102, role="Doctor",
                                   user_doctor_id="D1")
        # A Receptionist views any patient's history.
        items = self.h.patient_history(101, role="Receptionist")
        self.assertEqual(len(items), 9)
        # Deleting the clinical entry drops it from the timeline —
        # the rest of the history is untouched.
        self.h.delete_medical_record(self.seed["record"]["id"])
        kinds = [it["kind"] for it in self.h.patient_history(101)]
        self.assertNotIn("medical_record", kinds)
        self.assertEqual(len(kinds), 8)


class TestMedicalRecordsPersistence(unittest.TestCase):
    def test_records_survive_restart(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            _seed(h)
            record = h.add_medical_record(
                101, "D1", "Diagnosis", "Viral fever", "Rest.")
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_medical_records()), 1)
            loaded = h2.get_medical_record(record["id"])
            self.assertEqual(loaded["title"], "Viral fever")
            self.assertEqual(loaded["details"], "Rest.")
            # A fresh id keeps counting after a restart.
            record2 = h2.add_medical_record(
                102, "D2", "Diagnosis", "Cold", "Steam.")
            self.assertEqual(record2["id"], 2)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_old_data_without_records_table_still_loads(self):
        # A database made before Step 17 has no medical_records
        # table — opening it must create it and keep the old
        # patients and doctors.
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
            self.assertIn(101, h.patients_map)
            self.assertIn("D1", h.doctors_map)
            self.assertEqual(h.list_medical_records(), [])
            record = h.add_medical_record(
                101, "D1", "Diagnosis", "Viral fever", "Rest.")
            self.assertEqual(record["id"], 1)
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_medical_records()), 1)
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestServerMedicalRecords(unittest.TestCase):
    """Step 17 over HTTP: the history timeline, clinical entries
    (add / edit / delete), the patient detail payload and role rules."""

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
        server.auth_store.create_user("doc2", "doc123", "Doctor", "D2")
        cls.cookie = cls._login("admin", "admin123")
        cls.recep_cookie = cls._login("recep", "recep123")
        cls.doc1_cookie = cls._login("doc1", "doc123")
        cls.doc2_cookie = cls._login("doc2", "doc123")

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
        self.token, self.apt_id = _seed(server.hospital)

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

    def _add(self, pid=101, cookie: str | None = None, **extra):
        body = {"doctor_id": "D1", "record_type": "Diagnosis",
                "title": "Viral fever", "details": "Rest + fluids."}
        body.update(extra)
        return self._request("POST", f"/api/patients/{pid}/medical-records",
                             body, cookie=cookie)

    def test_add_history_and_patient_detail(self):
        status, payload = self._add()
        self.assertEqual(status, 200)
        record = payload["medical_record"]
        self.assertEqual(record["id"], 1)
        self.assertEqual(record["date"], TODAY)
        # The history shows the appointment + the new entry.
        status, payload = self._request("GET", "/api/patients/101/history")
        self.assertEqual(status, 200)
        self.assertEqual(payload["patient"]["name"], "Ali Khan")
        kinds = [it["kind"] for it in payload["history"]]
        self.assertIn("appointment", kinds)
        self.assertIn("medical_record", kinds)
        self.assertEqual(payload["summary"]["medical_record"], 1)
        self.assertEqual(payload["summary"]["appointment"], 1)
        # The clinical entries list, and the patient detail payload.
        status, payload = self._request(
            "GET", "/api/patients/101/medical-records")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["medical_records"]), 1)
        status, payload = self._request("GET", "/api/patients/101")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["medical_records"]), 1)
        self.assertEqual(payload["history_summary"]["medical_record"], 1)
        self.assertEqual(payload["history_summary"]["total"], 2)

    def test_add_errors(self):
        # No login at all: 401.
        status, payload = self._add(cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request(
            "GET", "/api/patients/101/history", cookie="")
        self.assertEqual(status, 401)
        # A Receptionist never writes clinical records: 403.
        status, payload = self._add(cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # Unknown patient / doctor: 404.
        status, payload = self._add(pid=999)
        self.assertEqual(status, 404)
        status, payload = self._add(doctor_id="D9")
        self.assertEqual(status, 404)
        # Bad type, empty title, empty details: 400.
        status, payload = self._add(record_type="Wrong")
        self.assertEqual(status, 400)
        status, payload = self._add(title="  ")
        self.assertEqual(status, 400)
        status, payload = self._add(details="")
        self.assertEqual(status, 400)
        status, payload = self._add(date="20-11-2026")
        self.assertEqual(status, 400)
        status, payload = self._add(apt_id="APT-9999")
        self.assertEqual(status, 400)
        # A Doctor adds for their OWN patient — and for no one else.
        status, payload = self._add(cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        status, payload = self._add(pid=102, cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._add(doctor_id="D2",
                                    cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # A Doctor with no care for the patient cannot read the history.
        status, payload = self._request(
            "GET", "/api/patients/102/history", cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "GET", "/api/patients/999/history")
        self.assertEqual(status, 404)

    def test_edit_and_delete(self):
        _, payload = self._add()
        rid = payload["medical_record"]["id"]
        # A Receptionist cannot edit: 403. A Doctor edits their own.
        status, payload = self._request(
            "POST", f"/api/medical-records/{rid}", {"title": "Nope"},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/medical-records/{rid}",
            {"title": "Viral fever — confirmed"},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["medical_record"]["title"],
                         "Viral fever — confirmed")
        # Another doctor's entry: 403. Nothing to change: 400.
        # (The second entry is added by Admin — patient 102 has no
        # care under D2 yet, so a Doctor could not add it.)
        _, payload = self._add(pid=102, doctor_id="D2")
        rid2 = payload["medical_record"]["id"]
        status, payload = self._request(
            "POST", f"/api/medical-records/{rid2}", {"title": "Mine"},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/medical-records/{rid}", {})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/medical-records/999", {"title": "x"})
        self.assertEqual(status, 404)
        # Delete: Doctor and Receptionist get 403, Admin deletes.
        status, payload = self._request(
            "DELETE", f"/api/medical-records/{rid}",
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", f"/api/medical-records/{rid}",
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", f"/api/medical-records/{rid}")
        self.assertEqual(status, 200)
        status, payload = self._request(
            "DELETE", f"/api/medical-records/{rid}")
        self.assertEqual(status, 404)
        # The history no longer shows the deleted entry.
        status, payload = self._request("GET", "/api/patients/101/history")
        kinds = [it["kind"] for it in payload["history"]]
        self.assertNotIn("medical_record", kinds)

    def test_history_view_roles(self):
        # A Receptionist views any patient's history; a Doctor only
        # their own; the patient detail never breaks for a Doctor
        # looking at another doctor's patient (empty summary).
        status, payload = self._request(
            "GET", "/api/patients/101/history", cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", "/api/patients/101/history", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", "/api/patients/101", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", "/api/patients/102", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["history_summary"]["total"], 0)


if __name__ == "__main__":
    unittest.main()
