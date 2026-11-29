"""Step 13 (Discharge + Prescription) tests.

Discharge frees the patient's bed at once and records who/when/why
(the record survives a restart); unpaid bills are a warning, never a
block. Prescriptions are medicines as line items linked to the
patient, the prescribing doctor and optionally one appointment; the
pharmacy dispenses them whole or item by item — a double dispense is
refused. Roles: Admin discharges/prescribes anyone; a Doctor only
their OWN patients and never dispenses; a Receptionist cannot
discharge or prescribe but CAN dispense. The API tests below run
against the real HTTP server (the TestServerAPI harness pattern from
test_server.py).
"""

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

ITEMS_TWO = [
    {"medicine": "Paracetamol", "dose": "500mg",
     "timing": "3 times a day after food", "duration": "5 days"},
    {"medicine": "Amoxicillin", "dose": "250mg",
     "timing": "2 times a day", "duration": "7 days",
     "notes": "Finish the full course"},
]


def _seed(h):
    """Two doctors, two patients, one bed occupied, one appointment
    under D1 and one unpaid bill for that patient."""
    h.add_doctor("D1", "Dr. Tariq", "Cardiology", 2500)
    h.add_doctor("D2", "Dr. Ayesha", "General Medicine", 2000)
    h.add_patient(101, "Ali Khan", 32, "Fever", phone="0300-1111111",
                  gender="Male")
    h.add_patient(102, "Fatima Noor", 28, "Cough", phone="0300-2222222",
                  gender="Female")
    h.beds[2] = 101  # Bed 3 occupied by Ali Khan
    token = h.book_appointment("D1", 101, appt_date="2026-11-29",
                               appt_time="09:00")
    h.create_bill(101, "D1", token)  # Rs 2500, stays Unpaid
    return token


class TestDischargeCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token = _seed(self.h)

    def test_discharge_frees_bed_and_persists(self):
        result = self.h.discharge_patient(
            101, reason="Recovered", notes="Fit to go home",
            discharged_by="admin")
        self.assertEqual(result["bed_freed"], 3)
        self.assertEqual(self.h.beds[2], 0)
        self.assertEqual(result["discharge"]["bed_no"], 3)
        self.assertEqual(result["discharge"]["reason"], "Recovered")
        self.assertEqual(result["discharge"]["discharged_by"], "admin")
        self.assertTrue(result["discharge"]["discharged_at"])
        # Unpaid bill is a warning, never a block.
        self.assertEqual(result["unpaid_bills"], 1)
        self.assertEqual(result["unpaid_total"], 2500)
        # The patient, their notes, appointments and bills all stay.
        self.assertIn(101, self.h.patients_map)
        self.assertIsNotNone(self.h.get_appointment("D1", self.token))
        self.assertEqual(len(self.h.billing.list_bills(patient_id=101)), 1)

    def test_discharge_persists_across_restart(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h1 = Hospital(db_path=path)
            _seed(h1)
            h1.discharge_patient(101, reason="Recovered",
                                 discharged_by="admin")
            h1.create_prescription(101, "D1", ITEMS_TWO)
            h2 = Hospital(db_path=path)
            self.assertEqual(h2.beds[2], 0)  # bed still free
            history = h2.discharge_history(101)
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["reason"], "Recovered")
            self.assertEqual(history[0]["discharged_by"], "admin")
            self.assertEqual(len(h2.list_prescriptions(patient_id=101)), 1)
            self.assertEqual(
                h2.list_prescriptions(patient_id=101)[0]["items"][1]
                ["medicine"], "Amoxicillin")
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_discharge_without_a_bed(self):
        # Fatima occupies no bed — a discharge from care is still
        # recorded, with no bed to free.
        result = self.h.discharge_patient(102, reason="OPD follow-up done",
                                          discharged_by="admin")
        self.assertIsNone(result["bed_freed"])
        self.assertIsNone(result["discharge"]["bed_no"])
        self.assertEqual(result["unpaid_bills"], 0)
        self.assertEqual(result["unpaid_total"], 0)
        self.assertTrue(
            self.h.patient_discharge_status(102)["discharged"])

    def test_discharge_unknown_patient(self):
        with self.assertRaises(ValueError):
            self.h.discharge_patient(999, discharged_by="admin")
        with self.assertRaises(ValueError):
            self.h.discharge_history(999)

    def test_discharge_status_marker_and_readmission(self):
        self.assertFalse(
            self.h.patient_discharge_status(101)["discharged"])
        self.h.discharge_patient(101, discharged_by="admin")
        self.assertTrue(
            self.h.patient_discharge_status(101)["discharged"])
        # Re-admission (a bed again) clears the marker — the history
        # stays on record.
        self.h.beds[0] = 101
        status = self.h.patient_discharge_status(101)
        self.assertFalse(status["discharged"])
        self.assertEqual(status["bed_no"], 1)
        self.assertEqual(len(self.h.discharge_history(101)), 1)

    def test_discharge_history_newest_first(self):
        self.h.discharge_patient(101, reason="First",
                                 discharged_by="admin")
        self.h.beds[4] = 101
        self.h.discharge_patient(101, reason="Second",
                                 discharged_by="admin")
        history = self.h.discharge_history(101)
        self.assertEqual([r["reason"] for r in history],
                         ["Second", "First"])
        self.assertEqual(history[0]["bed_no"], 5)
        self.assertEqual(history[1]["bed_no"], 3)


class TestPrescriptionCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token = _seed(self.h)
        apt_id = self.h.calendar_appointments(
            "2026-11-29", "2026-11-29")[0]["apt_id"]
        self.apt_id = apt_id

    def test_create_list_get(self):
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO,
                                        apt_id=self.apt_id)
        self.assertEqual(rx["status"], "Active")
        self.assertEqual(rx["apt_id"], self.apt_id)
        self.assertEqual(rx["doctor_name"], "Dr. Tariq")
        self.assertEqual(rx["patient_name"], "Ali Khan")
        self.assertEqual(len(rx["items"]), 2)
        self.assertEqual(rx["items"][1]["notes"],
                         "Finish the full course")
        self.assertEqual(rx["dispensed_count"], 0)
        self.assertEqual(rx["total_items"], 2)
        self.assertEqual(self.h.get_prescription(rx["id"])["id"], rx["id"])
        self.assertEqual(
            len(self.h.list_prescriptions(patient_id=101)), 1)
        self.assertEqual(
            len(self.h.list_prescriptions(doctor_id="D2")), 0)
        self.assertIsNone(self.h.get_prescription(999))

    def test_create_validation(self):
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", [])
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", [
                {"medicine": "", "dose": "500mg",
                 "timing": "3 times a day", "duration": "5 days"}])
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", [
                {"medicine": "Paracetamol", "dose": "",
                 "timing": "3 times a day", "duration": "5 days"}])
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", [
                {"medicine": "Paracetamol", "dose": "500mg",
                 "timing": "", "duration": "5 days"}])
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", [
                {"medicine": "Paracetamol", "dose": "500mg",
                 "timing": "3 times a day", "duration": ""}])
        with self.assertRaises(ValueError):
            self.h.create_prescription(999, "D1", ITEMS_TWO)
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D9", ITEMS_TWO)
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", ITEMS_TWO,
                                       apt_id="APT-9999")
        # An appointment that belongs to another patient.
        self.h.book_appointment("D2", 102, appt_date="2026-11-29",
                                appt_time="10:00")
        other_apt = [a for a in self.h.calendar_appointments(
            "2026-11-29", "2026-11-29")
            if a["patient_id"] == 102][0]["apt_id"]
        with self.assertRaises(ValueError):
            self.h.create_prescription(101, "D1", ITEMS_TWO,
                                       apt_id=other_apt)

    def test_dispense_whole(self):
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO)
        done = self.h.dispense_prescription(rx["id"], dispensed_by="recep")
        self.assertEqual(done["status"], "Dispensed")
        self.assertEqual(done["dispensed_by"], "recep")
        self.assertTrue(done["dispensed_at"])
        self.assertEqual(done["dispensed_count"], 2)
        self.assertTrue(all(i["dispensed"] for i in done["items"]))
        with self.assertRaises(ValueError):
            self.h.dispense_prescription(rx["id"], dispensed_by="recep")

    def test_dispense_partial_then_rest(self):
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO)
        part = self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                           positions=[0])
        self.assertEqual(part["status"], "Active")
        self.assertEqual(part["dispensed_count"], 1)
        self.assertTrue(part["items"][0]["dispensed"])
        self.assertFalse(part["items"][1]["dispensed"])
        # The same item twice is refused.
        with self.assertRaises(ValueError):
            self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                        positions=[0])
        done = self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                           positions=[1])
        self.assertEqual(done["status"], "Dispensed")
        self.assertEqual(done["dispensed_by"], "recep")

    def test_dispense_all_after_partial(self):
        # "Dispense all" after a partial dispense finishes the rest —
        # it must not trip over the item already handed out.
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO)
        self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                     positions=[0])
        done = self.h.dispense_prescription(rx["id"], dispensed_by="recep")
        self.assertEqual(done["status"], "Dispensed")
        self.assertEqual(done["dispensed_count"], 2)

    def test_dispense_invalid(self):
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO)
        with self.assertRaises(ValueError):
            self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                        positions=[5])
        with self.assertRaises(ValueError):
            self.h.dispense_prescription(rx["id"], dispensed_by="recep",
                                        positions=[])
        with self.assertRaises(ValueError):
            self.h.dispense_prescription(999, dispensed_by="recep")


class TestDischargeRoles(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token = _seed(self.h)

    def test_doctor_only_own_patients(self):
        # Fatima has no appointment under D1 — doc1 may not discharge
        # or prescribe for her.
        with self.assertRaises(PermissionError):
            self.h.discharge_patient(102, role="Doctor",
                                     user_doctor_id="D1")
        with self.assertRaises(PermissionError):
            self.h.create_prescription(102, "D1", ITEMS_TWO, role="Doctor",
                                       user_doctor_id="D1")
        # ... nor prescribe under another doctor.
        with self.assertRaises(PermissionError):
            self.h.create_prescription(101, "D2", ITEMS_TWO, role="Doctor",
                                       user_doctor_id="D1")
        # Ali HAS an appointment under D1 — doc1 may discharge and
        # prescribe for him, under D1.
        self.h.discharge_patient(101, role="Doctor", user_doctor_id="D1")
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO,
                                        role="Doctor", user_doctor_id="D1")
        self.assertEqual(rx["doctor_id"], "D1")

    def test_receptionist_cannot_discharge_or_prescribe(self):
        with self.assertRaises(PermissionError):
            self.h.discharge_patient(101, role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.create_prescription(101, "D1", ITEMS_TWO,
                                       role="Receptionist")

    def test_doctor_cannot_dispense_receptionist_can(self):
        rx = self.h.create_prescription(101, "D1", ITEMS_TWO)
        with self.assertRaises(PermissionError):
            self.h.dispense_prescription(rx["id"], role="Doctor")
        done = self.h.dispense_prescription(rx["id"], role="Receptionist",
                                           dispensed_by="recep")
        self.assertEqual(done["status"], "Dispensed")

    def test_doctor_list_scoping(self):
        self.h.create_prescription(101, "D1", ITEMS_TWO)
        self.h.create_prescription(102, "D2", ITEMS_TWO)
        # doc1 only ever sees D1's prescriptions.
        rows = self.h.list_prescriptions(role="Doctor",
                                         user_doctor_id="D1")
        self.assertEqual([r["doctor_id"] for r in rows], ["D1"])
        rows = self.h.list_prescriptions(patient_id=102, role="Doctor",
                                         user_doctor_id="D1")
        self.assertEqual(rows, [])


class TestOldDatabaseLoads(unittest.TestCase):
    def test_database_without_discharge_tables(self):
        """A hospital.db made before Step 13 has no discharges /
        prescriptions tables — opening it must still load the old
        patients/doctors, and discharge + prescription must work
        (the tables are created on connect)."""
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
            result = h.discharge_patient(101, reason="Recovered",
                                         discharged_by="admin")
            self.assertEqual(result["discharge"]["patient_name"],
                             "Ali Khan")
            rx = h.create_prescription(101, "D1", ITEMS_TWO)
            self.assertEqual(rx["items"][0]["medicine"], "Paracetamol")
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.discharge_history(101)), 1)
            self.assertEqual(
                len(h2.list_prescriptions(patient_id=101)), 1)
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestServerDischargePrescription(unittest.TestCase):
    """Step 13 over HTTP: discharge / prescription endpoints, the
    patient-detail payload and role rules."""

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
        self.token = _seed(server.hospital)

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

    def _write_rx(self, cookie=None):
        return self._request(
            "POST", "/api/patients/101/prescriptions",
            {"doctor_id": "D1", "items": ITEMS_TWO}, cookie=cookie)

    def test_discharge_endpoint_and_detail_payload(self):
        status, payload = self._request(
            "POST", "/api/patients/101/discharge",
            {"reason": "Recovered", "notes": "Fit to go home"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["bed_freed"], 3)
        self.assertEqual(payload["unpaid_bills"], 1)
        self.assertEqual(payload["unpaid_total"], 2500)
        self.assertIn("Warning", payload["message"])
        self.assertEqual(payload["discharge"]["reason"], "Recovered")
        # The patient detail now carries the discharge + marker.
        status, payload = self._request("GET", "/api/patients/101")
        self.assertEqual(status, 200)
        self.assertTrue(payload["patient"]["discharged"])
        self.assertEqual(len(payload["discharge_history"]), 1)
        self.assertEqual(payload["unpaid_total"], 2500)
        self.assertTrue(payload["discharge_status"]["discharged"])
        # The history endpoint agrees.
        status, payload = self._request(
            "GET", "/api/patients/101/discharge")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["history"]), 1)
        # The patient list (via /api/state) carries the marker too.
        status, payload = self._request("GET", "/api/state")
        patients = {p["id"]: p for p in payload["state"]["patients"]}
        self.assertTrue(patients[101]["discharged"])
        self.assertFalse(patients[102]["discharged"])

    def test_discharge_404_and_400(self):
        status, payload = self._request(
            "POST", "/api/patients/999/discharge", {"reason": "x"})
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/patients/abc/discharge", {"reason": "x"})
        self.assertEqual(status, 400)
        status, payload = self._request("GET", "/api/patients/999/discharge")
        self.assertEqual(status, 404)

    def test_discharge_roles_api(self):
        # Receptionist cannot discharge at all.
        status, payload = self._request(
            "POST", "/api/patients/101/discharge", {"reason": "x"},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # doc2 (D2) cannot discharge Ali — his appointment is under D1.
        status, payload = self._request(
            "POST", "/api/patients/101/discharge", {"reason": "x"},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # doc1 (D1) can — Ali is his patient.
        status, payload = self._request(
            "POST", "/api/patients/101/discharge", {"reason": "Recovered"},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["discharge"]["discharged_by"], "doc1")

    def test_prescription_endpoints(self):
        status, payload = self._write_rx()
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        rid = payload["prescription"]["id"]
        self.assertEqual(payload["prescription"]["status"], "Active")
        self.assertEqual(len(payload["prescription"]["items"]), 2)
        # List + single read.
        status, payload = self._request(
            "GET", "/api/patients/101/prescriptions")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["prescriptions"]), 1)
        status, payload = self._request("GET", f"/api/prescriptions/{rid}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["prescription"]["doctor_name"],
                         "Dr. Tariq")
        # The patient detail carries the prescription too.
        status, payload = self._request("GET", "/api/patients/101")
        self.assertEqual(len(payload["prescriptions"]), 1)
        # Dispense as Receptionist.
        status, payload = self._request(
            "POST", f"/api/prescriptions/{rid}/dispense", {},
            cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["prescription"]["status"], "Dispensed")
        # A second dispense is refused.
        status, payload = self._request(
            "POST", f"/api/prescriptions/{rid}/dispense", {})
        self.assertEqual(status, 400)
        # Unknown prescription.
        status, payload = self._request("GET", "/api/prescriptions/999")
        self.assertEqual(status, 404)

    def test_prescription_validation_api(self):
        status, payload = self._request(
            "POST", "/api/patients/101/prescriptions",
            {"doctor_id": "D1", "items": []})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/101/prescriptions",
            {"doctor_id": "D1", "items": [
                {"medicine": "Paracetamol", "dose": "",
                 "timing": "3 times a day", "duration": "5 days"}]})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/101/prescriptions",
            {"items": ITEMS_TWO})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/999/prescriptions",
            {"doctor_id": "D1", "items": ITEMS_TWO})
        self.assertEqual(status, 404)

    def test_prescription_roles_api(self):
        # Receptionist cannot write.
        status, payload = self._write_rx(cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # doc2 cannot write under D1's patient (Ali is D1's).
        status, payload = self._request(
            "POST", "/api/patients/101/prescriptions",
            {"doctor_id": "D2", "items": ITEMS_TWO},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # doc1 writes under D1.
        status, payload = self._write_rx(cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        rid = payload["prescription"]["id"]
        # A Doctor cannot dispense.
        status, payload = self._request(
            "POST", f"/api/prescriptions/{rid}/dispense", {},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # doc2 cannot even READ doc1's prescription.
        status, payload = self._request(
            "GET", f"/api/prescriptions/{rid}", cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # doc2 sees no prescriptions for Ali (D1's patient).
        status, payload = self._request(
            "GET", "/api/patients/101/prescriptions",
            cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["prescriptions"], [])

    def test_unauthenticated_is_401(self):
        status, payload = self._request(
            "GET", "/api/patients/101/discharge", cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request(
            "POST", "/api/patients/101/discharge", {"reason": "x"},
            cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request(
            "POST", "/api/patients/101/prescriptions",
            {"doctor_id": "D1", "items": ITEMS_TWO}, cookie="")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
