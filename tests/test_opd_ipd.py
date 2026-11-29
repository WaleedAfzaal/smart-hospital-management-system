"""Step 15 (OPD / IPD Management) tests.

OPD visits are walk-in outpatient visits: Waiting -> In Consultation
-> Completed (or Cancelled from Waiting / In Consultation). The
consultation fee is the doctor's fee, frozen into the visit at
registration, and a Completed visit is billed through billing.py the
same way appointments are (first line = consultation fee, one bill
per visit). IPD admissions put a patient in a bed: the bed must be
free (an occupied bed is refused with a plain message naming the
patient in it) and the patient must not already be admitted. The
ward is only a simple label (General / Male / Female / Children /
ICU). Discharging an admitted patient goes through the Step 13
discharge flow — it closes the admission (with the discharge id on
it) and frees the bed.

Roles: Admin registers / starts / completes / cancels / bills /
admits anyone; a Doctor registers / starts / completes / cancels
only their OWN patients under their own doctor and never admits or
bills; a Receptionist registers / cancels / bills / admits and
views, but never starts or completes a consultation. The API tests
run against the real HTTP server (the TestServerAPI harness pattern
from test_server.py / test_laboratory.py).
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
    token = h.book_appointment("D1", 101, False, "2026-11-29", "09:00")
    apt_id = h.get_appointment("D1", token)["apt_id"]
    return token, apt_id


class TestOpdVisitsCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token, self.apt_id = _seed(self.h)

    def test_register_walk_in(self):
        visit = self.h.register_opd_visit(
            101, "D1", "Fever for 3 days", created_by="recep")
        self.assertEqual(visit["id"], 1)
        self.assertEqual(visit["patient_id"], 101)
        self.assertEqual(visit["patient_name"], "Ali Khan")
        self.assertEqual(visit["doctor_id"], "D1")
        self.assertEqual(visit["doctor_name"], "Dr. Tariq")
        self.assertEqual(visit["fee"], 2500)  # the doctor's fee
        self.assertEqual(visit["status"], "Waiting")
        self.assertEqual(visit["date"], TODAY)
        self.assertIsNone(visit["time"])
        self.assertIsNone(visit["apt_id"])
        self.assertIsNone(visit["bill_id"])
        self.assertEqual(visit["created_by"], "recep")
        self.assertEqual(self.h.get_opd_visit(1), visit)

    def test_register_with_appointment_link_and_time(self):
        visit = self.h.register_opd_visit(
            101, "D1", "Follow-up", apt_id=self.apt_id,
            appt_time="15:30")
        self.assertEqual(visit["apt_id"], self.apt_id)
        self.assertEqual(visit["time"], "15:30")

    def test_register_validations(self):
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(999, "D1", "Fever")
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D9", "Fever")
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D1", "Fever",
                                      apt_id="APT-9999")
        # An appointment that belongs to another patient.
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(102, "D1", "Fever",
                                      apt_id=self.apt_id)
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D1", "   ")
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D1", "Fever",
                                      appt_date="2026-13-40")
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D1", "Fever",
                                      appt_time="25:99")
        with self.assertRaises(ValueError):
            self.h.register_opd_visit(101, "D1", "Fever",
                                      appt_time="3pm")

    def test_opd_lifecycle(self):
        visit = self.h.register_opd_visit(101, "D1", "Fever")
        # Cannot complete a visit that is still Waiting.
        with self.assertRaises(ValueError):
            self.h.complete_opd_visit(visit["id"])
        started = self.h.start_opd_visit(visit["id"], started_by="admin")
        self.assertEqual(started["status"], "In Consultation")
        # Cannot start twice.
        with self.assertRaises(ValueError):
            self.h.start_opd_visit(visit["id"])
        done = self.h.complete_opd_visit(visit["id"],
                                         completed_by="admin")
        self.assertEqual(done["status"], "Completed")
        # A Completed visit can never be started, completed or
        # cancelled again.
        with self.assertRaises(ValueError):
            self.h.start_opd_visit(visit["id"])
        with self.assertRaises(ValueError):
            self.h.complete_opd_visit(visit["id"])
        with self.assertRaises(ValueError):
            self.h.cancel_opd_visit(visit["id"])
        with self.assertRaises(ValueError):
            self.h.start_opd_visit(999)

    def test_opd_cancel_from_waiting_and_consultation(self):
        v1 = self.h.register_opd_visit(101, "D1", "Fever")
        cancelled = self.h.cancel_opd_visit(v1["id"])
        self.assertEqual(cancelled["status"], "Cancelled")
        v2 = self.h.register_opd_visit(102, "D2", "Cough")
        self.h.start_opd_visit(v2["id"])
        cancelled = self.h.cancel_opd_visit(v2["id"])
        self.assertEqual(cancelled["status"], "Cancelled")
        # A Cancelled visit cannot move anywhere.
        with self.assertRaises(ValueError):
            self.h.start_opd_visit(v2["id"])

    def test_opd_fee_frozen_at_registration(self):
        visit = self.h.register_opd_visit(101, "D1", "Fever")
        # The doctor's fee changes afterwards — the visit keeps the
        # fee it was registered with.
        self.h.doctors_map["D1"]["fee"] = 3000
        self.assertEqual(self.h.get_opd_visit(visit["id"])["fee"], 2500)
        # The bill uses the frozen fee, not the new one.
        self.h.start_opd_visit(visit["id"])
        self.h.complete_opd_visit(visit["id"])
        bill = self.h.generate_opd_bill(visit["id"])
        self.assertEqual(bill["total"], 2500)
        self.assertEqual(bill["items"][0]["amount"], 2500)

    def test_opd_bill(self):
        visit = self.h.register_opd_visit(101, "D1", "Fever")
        # Only a Completed visit can be billed.
        with self.assertRaises(ValueError):
            self.h.generate_opd_bill(visit["id"])
        self.h.start_opd_visit(visit["id"])
        self.h.complete_opd_visit(visit["id"])
        bill = self.h.generate_opd_bill(visit["id"])
        self.assertEqual(bill["patient_id"], 101)
        self.assertEqual(bill["doctor_id"], "D1")
        self.assertEqual(bill["token"], "OPD-1")
        self.assertEqual(bill["total"], 2500)
        self.assertEqual(bill["status"], "Unpaid")
        self.assertEqual(self.h.get_opd_visit(visit["id"])["bill_id"],
                         bill["id"])
        # One bill per visit — a second bill is refused.
        with self.assertRaises(ValueError):
            self.h.generate_opd_bill(visit["id"])
        with self.assertRaises(ValueError):
            self.h.generate_opd_bill(999)

    def test_opd_role_rules(self):
        # A Doctor registers only their OWN patients under their own
        # doctor: D1 owns 101 (appointment), nobody owns 102.
        visit = self.h.register_opd_visit(
            101, "D1", "Fever", role="Doctor", user_doctor_id="D1")
        self.assertEqual(visit["status"], "Waiting")
        with self.assertRaises(PermissionError):
            self.h.register_opd_visit(
                102, "D1", "Cough", role="Doctor", user_doctor_id="D1")
        with self.assertRaises(PermissionError):
            self.h.register_opd_visit(
                101, "D2", "Fever", role="Doctor", user_doctor_id="D1")
        # A Receptionist registers anyone, but never starts or
        # completes a consultation.
        v2 = self.h.register_opd_visit(102, "D2", "Cough",
                                       role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.start_opd_visit(v2["id"], role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.complete_opd_visit(v2["id"], role="Receptionist")
        # A Doctor cannot start / complete another doctor's visit.
        v3 = self.h.register_opd_visit(102, "D2", "Cough")
        with self.assertRaises(PermissionError):
            self.h.start_opd_visit(v3["id"], role="Doctor",
                                   user_doctor_id="D1")
        # ...but the visit's own Doctor can, and a Receptionist may
        # cancel any visit while a Doctor may cancel only their own.
        self.h.start_opd_visit(v3["id"], role="Doctor",
                               user_doctor_id="D2")
        with self.assertRaises(PermissionError):
            self.h.complete_opd_visit(v3["id"], role="Doctor",
                                      user_doctor_id="D1")
        done = self.h.complete_opd_visit(v3["id"], role="Doctor",
                                         user_doctor_id="D2")
        self.assertEqual(done["status"], "Completed")
        # A Doctor may never bill; a Receptionist may.
        with self.assertRaises(PermissionError):
            self.h.generate_opd_bill(v3["id"], role="Doctor")
        bill = self.h.generate_opd_bill(v3["id"], role="Receptionist")
        self.assertEqual(bill["total"], 2000)

    def test_list_opd_visits_filters(self):
        v1 = self.h.register_opd_visit(101, "D1", "Fever")
        v2 = self.h.register_opd_visit(102, "D2", "Cough")
        v3 = self.h.register_opd_visit(101, "D1", "Headache")
        self.h.start_opd_visit(v3["id"])
        self.h.complete_opd_visit(v3["id"])
        # Newest first.
        self.assertEqual([v["id"] for v in self.h.list_opd_visits()],
                         [3, 2, 1])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(patient_id=101)],
            [3, 1])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(doctor_id="D2")],
            [2])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(status="Completed")],
            [3])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(date=TODAY)],
            [3, 2, 1])
        self.assertEqual(self.h.list_opd_visits(date="2026-01-01"), [])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(q="fever")], [1])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(q="ALI")], [3, 1])
        # A Doctor linked to one doctor only ever sees that doctor's
        # visits, whatever they ask for — asking for another
        # doctor's list still returns their own (the lab pattern).
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(
                role="Doctor", user_doctor_id="D1")], [3, 1])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(
                doctor_id="D2", role="Doctor", user_doctor_id="D1")],
            [3, 1])
        self.assertEqual(
            [v["id"] for v in self.h.list_opd_visits(
                doctor_id="D2", role="Doctor", user_doctor_id=None)], [2])
        # Unknown patient / doctor filters give an empty list.
        self.assertEqual(self.h.list_opd_visits(patient_id=999), [])
        self.assertEqual(self.h.list_opd_visits(doctor_id="D9"), [])


class TestIpdAdmissionsCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token, self.apt_id = _seed(self.h)

    def test_admit_patient(self):
        adm = self.h.admit_patient(101, "D1", 3, ward="Male",
                                   reason="Typhoid — needs IV fluids",
                                   admitted_by="recep")
        self.assertEqual(adm["id"], 1)
        self.assertEqual(adm["patient_id"], 101)
        self.assertEqual(adm["patient_name"], "Ali Khan")
        self.assertEqual(adm["doctor_id"], "D1")
        self.assertEqual(adm["bed_no"], 3)
        self.assertEqual(adm["ward"], "Male")
        self.assertEqual(adm["reason"], "Typhoid — needs IV fluids")
        self.assertEqual(adm["status"], "Admitted")
        self.assertIsNone(adm["discharge_id"])
        self.assertIsNone(adm["discharged_at"])
        self.assertEqual(adm["admitted_by"], "recep")
        self.assertTrue(adm["admission_date"].startswith(TODAY))
        # The admission occupies the bed at once.
        self.assertEqual(self.h.patient_bed(101), 3)
        self.assertEqual(self.h.get_ipd_admission(1), adm)

    def test_admit_ward_defaults_and_blank(self):
        adm = self.h.admit_patient(101, "D1", 1)
        self.assertEqual(adm["ward"], "General")
        adm2 = self.h.admit_patient(102, "D2", 2, ward="  ")
        self.assertEqual(adm2["ward"], "General")

    def test_admit_validations(self):
        with self.assertRaises(ValueError):
            self.h.admit_patient(999, "D1", 1)
        with self.assertRaises(ValueError):
            self.h.admit_patient(101, "D9", 1)
        with self.assertRaises(ValueError):
            self.h.admit_patient(101, "D1", 0)
        with self.assertRaises(ValueError):
            self.h.admit_patient(101, "D1", 11)
        with self.assertRaises(ValueError):
            self.h.admit_patient(101, "D1", "three")
        # A Doctor may never admit (bed management is Admin +
        # Receptionist).
        with self.assertRaises(PermissionError):
            self.h.admit_patient(101, "D1", 1, role="Doctor",
                                 user_doctor_id="D1")
        # A Receptionist may admit.
        adm = self.h.admit_patient(101, "D1", 1, role="Receptionist")
        self.assertEqual(adm["status"], "Admitted")

    def test_admit_occupied_bed_refused_naming_patient(self):
        self.h.admit_patient(101, "D1", 3, ward="Male")
        with self.assertRaises(ValueError) as ctx:
            self.h.admit_patient(102, "D2", 3, ward="Female")
        self.assertIn("Bed 3 is already occupied by Ali Khan",
                      str(ctx.exception))
        # The bed menu can also occupy a bed — the same refusal
        # applies (the bed-occupancy rule is shared). The bed menu
        # writes self.beds directly, so the test does the same.
        self.h.beds[4] = 102  # bed 5
        self.h._persist()
        with self.assertRaises(ValueError) as ctx:
            self.h.admit_patient(101, "D1", 5)
        self.assertIn("Bed 5 is already occupied by Fatima Noor",
                      str(ctx.exception))
        # And a bed taken through the bed menu stays taken after a
        # failed admission attempt.
        self.assertEqual(self.h.patient_bed(102), 5)

    def test_admit_double_admission_refused(self):
        self.h.admit_patient(101, "D1", 3, ward="Male")
        with self.assertRaises(ValueError) as ctx:
            self.h.admit_patient(101, "D2", 4, ward="General")
        self.assertIn("already admitted", str(ctx.exception))
        # Bed 4 was never taken by the failed attempt.
        self.assertEqual(self.h.patient_bed(101), 3)
        self.assertEqual(self.h.beds[3], 0)

    def test_bed_occupancy(self):
        self.h.admit_patient(101, "D1", 3, ward="Male")
        self.h.beds[4] = 102  # bed 5, taken through the bed menu
        self.h._persist()
        beds = self.h.bed_occupancy()
        self.assertEqual(len(beds), 10)
        self.assertEqual(beds[2]["bed_no"], 3)
        self.assertFalse(beds[2]["free"])
        self.assertEqual(beds[2]["patient_name"], "Ali Khan")
        self.assertEqual(beds[2]["ward"], "Male")
        self.assertEqual(beds[2]["admission_id"], 1)
        self.assertEqual(beds[4]["ward"], "—")
        self.assertIsNone(beds[4]["admission_id"])
        self.assertTrue(beds[0]["free"])
        self.assertIsNone(beds[0]["patient_id"])

    def test_discharge_closes_admission_and_frees_bed(self):
        adm = self.h.admit_patient(101, "D1", 3, ward="Male",
                                   reason="Typhoid")
        result = self.h.discharge_patient(
            101, reason="Recovered", discharged_by="admin")
        self.assertEqual(result["admission_closed"], adm["id"])
        self.assertEqual(result["bed_freed"], 3)
        closed = self.h.get_ipd_admission(adm["id"])
        self.assertEqual(closed["status"], "Discharged")
        self.assertEqual(closed["discharge_id"],
                         result["discharge"]["id"])
        self.assertIsNotNone(closed["discharged_at"])
        self.assertTrue(closed["discharged_at"].startswith(TODAY))
        # The bed is free again and the patient can be re-admitted.
        self.assertEqual(self.h.bed_occupancy()[2]["free"], True)
        self.assertIsNone(self.h.patient_bed(101))
        adm2 = self.h.admit_patient(101, "D1", 3, ward="Male")
        self.assertEqual(adm2["id"], 2)
        # History keeps both admissions, newest first.
        rows = self.h.list_ipd_admissions(patient_id=101)
        self.assertEqual([a["id"] for a in rows], [2, 1])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                status="Admitted")], [2])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                status="Discharged")], [1])

    def test_discharge_without_admission(self):
        result = self.h.discharge_patient(
            102, reason="OPD follow-up done", discharged_by="admin")
        self.assertIsNone(result["admission_closed"])
        self.assertIsNone(result["bed_freed"])

    def test_delete_patient_closes_admission(self):
        self.h.admit_patient(101, "D1", 3, ward="Male")
        self.h.delete_patient(101)
        closed = self.h.get_ipd_admission(1)
        self.assertEqual(closed["status"], "Discharged")
        self.assertIsNone(closed["discharge_id"])
        self.assertTrue(self.h.bed_occupancy()[2]["free"])

    def test_list_ipd_admissions_filters(self):
        a1 = self.h.admit_patient(101, "D1", 3, ward="Male")
        a2 = self.h.admit_patient(102, "D2", 4, ward="Female")
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions()], [2, 1])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                patient_id=102)], [2])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                doctor_id="D1")], [1])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(q="female")],
            [2])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(q="ALI")], [1])
        # A Doctor linked to one doctor only ever sees that doctor's
        # admissions, whatever they ask for — asking for another
        # doctor's list still returns their own (the lab pattern).
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                role="Doctor", user_doctor_id="D2")], [2])
        self.assertEqual(
            [a["id"] for a in self.h.list_ipd_admissions(
                doctor_id="D1", role="Doctor", user_doctor_id="D2")], [2])
        self.assertEqual(self.h.list_ipd_admissions(patient_id=999), [])
        self.assertEqual(self.h.list_ipd_admissions(doctor_id="D9"), [])

    def test_opd_ipd_summary(self):
        v1 = self.h.register_opd_visit(101, "D1", "Fever")
        v2 = self.h.register_opd_visit(102, "D2", "Cough")
        self.h.start_opd_visit(v2["id"])
        self.h.complete_opd_visit(v2["id"])
        v3 = self.h.register_opd_visit(101, "D1", "Headache")
        self.h.cancel_opd_visit(v3["id"])
        self.h.admit_patient(101, "D1", 3, ward="Male")
        summary = self.h.opd_ipd_summary(TODAY, TODAY)
        self.assertEqual(summary["opd_waiting"], 1)
        self.assertEqual(summary["opd_in_consultation"], 0)
        self.assertEqual(summary["opd_completed"], 1)
        self.assertEqual(summary["opd_cancelled"], 1)
        self.assertEqual(summary["opd_total"], 3)
        self.assertEqual(summary["admissions_current"], 1)
        self.assertEqual(summary["beds_occupied"], 1)
        self.assertEqual(summary["beds_total"], 10)
        self.assertEqual(summary["bed_occupancy_pct"], 10.0)
        # Doctor / department filters narrow the OPD counts only.
        self.assertEqual(
            self.h.opd_ipd_summary(TODAY, TODAY,
                                   doctor_id="D1")["opd_total"], 2)
        self.assertEqual(
            self.h.opd_ipd_summary(TODAY, TODAY,
                                   department="General Medicine"
                                   )["opd_total"], 1)
        self.assertEqual(
            self.h.opd_ipd_summary(TODAY, TODAY,
                                   doctor_id="D1")["admissions_current"],
            1)
        # Another date range has no OPD visits.
        self.assertEqual(
            self.h.opd_ipd_summary("2026-01-01", "2026-01-31"
                                   )["opd_total"], 0)


class TestOpdIpdReport(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token, self.apt_id = _seed(self.h)

    def test_report_carries_opd_ipd_block(self):
        visit = self.h.register_opd_visit(101, "D1", "Fever")
        self.h.start_opd_visit(visit["id"])
        self.h.complete_opd_visit(visit["id"])
        self.h.admit_patient(102, "D2", 4, ward="Female")
        report = self.h.appointment_report(period="daily",
                                           date=TODAY)
        block = report["opd_ipd"]
        self.assertEqual(block["opd_total"], 1)
        self.assertEqual(block["opd_completed"], 1)
        self.assertEqual(block["admissions_current"], 1)
        self.assertEqual(block["beds_occupied"], 1)
        self.assertEqual(block["bed_occupancy_pct"], 10.0)
        csv_text = self.h.report_to_csv(report)
        self.assertIn("OPD / IPD", csv_text)
        self.assertIn("Current admissions", csv_text)
        self.assertIn("Beds occupied", csv_text)


class TestOpdIpdPersistence(unittest.TestCase):
    def test_visits_and_admissions_survive_restart(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            _seed(h)
            visit = h.register_opd_visit(101, "D1", "Fever")
            h.start_opd_visit(visit["id"])
            adm = h.admit_patient(102, "D2", 4, ward="Female",
                                  reason="Pneumonia")
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_opd_visits()), 1)
            loaded = h2.get_opd_visit(visit["id"])
            self.assertEqual(loaded["status"], "In Consultation")
            self.assertEqual(loaded["reason"], "Fever")
            self.assertEqual(len(h2.list_ipd_admissions()), 1)
            self.assertEqual(
                h2.get_ipd_admission(adm["id"])["status"], "Admitted")
            self.assertEqual(h2.patient_bed(102), 4)
            # A fresh id keeps counting after a restart.
            visit2 = h2.register_opd_visit(102, "D2", "Cough")
            self.assertEqual(visit2["id"], 2)
            adm2 = h2.admit_patient(101, "D1", 1, ward="Male")
            self.assertEqual(adm2["id"], 2)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_old_data_without_opd_tables_still_loads(self):
        # A database made before Step 15 has no opd_visits /
        # ipd_admissions tables — opening it must create them and
        # keep the old patients and doctors.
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
            self.assertEqual(h.list_opd_visits(), [])
            self.assertEqual(h.list_ipd_admissions(), [])
            visit = h.register_opd_visit(101, "D1", "Fever")
            self.assertEqual(visit["id"], 1)
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_opd_visits()), 1)
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestServerOpdIpd(unittest.TestCase):
    """Step 15 over HTTP: register / start / complete / cancel /
    bill an OPD visit, admit to a bed, bed occupancy, the patient
    detail payload, reports and role rules."""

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

    def _visit(self, pid=101, doctor_id="D1", cookie=None):
        return self._request(
            "POST", "/api/opd/visits",
            {"patient_id": pid, "doctor_id": doctor_id,
             "reason": "Fever"}, cookie=cookie)

    def test_register_and_lifecycle_endpoints(self):
        status, payload = self._visit()
        self.assertEqual(status, 200)
        self.assertEqual(payload["opd_visit"]["status"], "Waiting")
        self.assertEqual(payload["opd_visit"]["fee"], 2500)
        vid = payload["opd_visit"]["id"]
        # One visit, by id and in the list.
        status, payload = self._request("GET", f"/api/opd/visits/{vid}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["opd_visit"]["id"], vid)
        status, payload = self._request("GET", "/api/opd/visits")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["opd_visits"]), 1)
        # Start -> Complete -> Bill.
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/start", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["opd_visit"]["status"], "In Consultation")
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/complete", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["opd_visit"]["status"], "Completed")
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/bill", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["bill"]["total"], 2500)
        self.assertEqual(payload["bill"]["token"], "OPD-1")
        self.assertEqual(payload["opd_visit"]["bill_id"],
                         payload["bill"]["id"])
        # A second bill is refused.
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/bill", {})
        self.assertEqual(status, 400)

    def test_register_errors(self):
        # No login at all: 401.
        status, payload = self._request(
            "POST", "/api/opd/visits",
            {"patient_id": 101, "doctor_id": "D1", "reason": "Fever"},
            cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request("GET", "/api/opd/visits",
                                        cookie="")
        self.assertEqual(status, 401)
        # Unknown patient / doctor: 404; empty reason: 400.
        status, payload = self._visit(pid=999)
        self.assertEqual(status, 404)
        status, payload = self._visit(doctor_id="D9")
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/opd/visits",
            {"patient_id": 101, "doctor_id": "D1", "reason": "  "})
        self.assertEqual(status, 400)
        # Unknown visit: 404 on every action.
        for action in ("start", "complete", "cancel", "bill"):
            status, payload = self._request(
                "POST", f"/api/opd/visits/999/{action}", {})
            self.assertEqual(status, 404, action)
        status, payload = self._request("GET", "/api/opd/visits/999")
        self.assertEqual(status, 404)
        # Bad status / date filters: 400.
        status, payload = self._request(
            "GET", "/api/opd/visits?status=Nope")
        self.assertEqual(status, 400)
        status, payload = self._request(
            "GET", "/api/opd/visits?date=2026-13-40")
        self.assertEqual(status, 400)

    def test_opd_role_rules_over_http(self):
        # A Receptionist registers and cancels, but never starts or
        # completes a consultation.
        status, payload = self._visit(cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        vid = payload["opd_visit"]["id"]
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/start", {},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/opd/visits/{vid}/cancel", {},
            cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        # A Doctor registers only their own patient (101 has an
        # appointment with D1; 102 has none) under their own doctor.
        status, payload = self._visit(cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        vid = payload["opd_visit"]["id"]
        status, payload = self._visit(pid=102, cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._visit(doctor_id="D2",
                                      cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # A Doctor cannot start / complete another doctor's visit,
        # and cannot bill or admit at all.
        status, payload = self._visit(pid=102, doctor_id="D2")
        self.assertEqual(status, 200)
        other = payload["opd_visit"]["id"]
        status, payload = self._request(
            "POST", f"/api/opd/visits/{other}/start", {},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 1},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # The visit's own Doctor can start and complete it.
        status, payload = self._request(
            "POST", f"/api/opd/visits/{other}/start", {},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", f"/api/opd/visits/{other}/complete", {},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", f"/api/opd/visits/{other}/bill", {},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # A Doctor linked to one doctor only ever sees that doctor's
        # visits in the list and cannot read another doctor's visit.
        status, payload = self._request(
            "GET", "/api/opd/visits", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(
            {v["doctor_id"] for v in payload["opd_visits"]}, {"D1"})
        status, payload = self._request(
            "GET", f"/api/opd/visits/{other}", cookie=self.doc1_cookie)
        self.assertEqual(status, 403)

    def test_admit_and_bed_occupancy_endpoints(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 3,
             "ward": "Male", "reason": "Typhoid"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["status"], "Admitted")
        self.assertEqual(payload["ipd_admission"]["ward"], "Male")
        aid = payload["ipd_admission"]["id"]
        # The same bed is refused for another patient, naming the
        # patient in it.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 3,
             "ward": "Female"})
        self.assertEqual(status, 400)
        self.assertIn("Ali Khan", payload["error"])
        # The same patient cannot be admitted twice.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 4,
             "ward": "Male"})
        self.assertEqual(status, 400)
        self.assertIn("already admitted", payload["error"])
        # Bed occupancy shows who is where.
        status, payload = self._request("GET", "/api/ipd/beds")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 10)
        self.assertEqual(payload["occupied"], 1)
        bed3 = payload["beds"][2]
        self.assertEqual(bed3["patient_name"], "Ali Khan")
        self.assertEqual(bed3["ward"], "Male")
        self.assertEqual(bed3["admission_id"], aid)
        self.assertTrue(payload["beds"][0]["free"])
        # Admissions list + one admission.
        status, payload = self._request("GET", "/api/ipd/admissions")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["ipd_admissions"]), 1)
        status, payload = self._request(
            "GET", f"/api/ipd/admissions/{aid}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["id"], aid)
        status, payload = self._request("GET", "/api/ipd/admissions/999")
        self.assertEqual(status, 404)
        # Bad bed / ward-less admit: 400 / ward defaults to General.
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 11})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 102, "doctor_id": "D2", "bed_no": 4})
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["ward"], "General")

    def test_discharge_via_step13_closes_admission(self):
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 3,
             "ward": "Male", "reason": "Typhoid"})
        aid = payload["ipd_admission"]["id"]
        status, payload = self._request(
            "POST", "/api/patients/101/discharge",
            {"reason": "Recovered"})
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", f"/api/ipd/admissions/{aid}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["ipd_admission"]["status"], "Discharged")
        self.assertIsNotNone(payload["ipd_admission"]["discharge_id"])
        self.assertIsNotNone(payload["ipd_admission"]["discharged_at"])
        status, payload = self._request("GET", "/api/ipd/beds")
        self.assertEqual(payload["occupied"], 0)
        self.assertTrue(payload["beds"][2]["free"])

    def test_patient_detail_carries_opd_ipd(self):
        self._visit()
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 3,
             "ward": "Male"})
        self.assertEqual(status, 200)
        status, payload = self._request("GET", "/api/patients/101")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["opd_visits"]), 1)
        self.assertEqual(payload["opd_visits"][0]["status"], "Waiting")
        self.assertEqual(len(payload["ipd_admissions"]), 1)
        self.assertEqual(payload["ipd_admissions"][0]["status"],
                         "Admitted")
        # A Doctor linked to another doctor sees none of them.
        status, payload = self._request(
            "GET", "/api/patients/101", cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["opd_visits"], [])
        self.assertEqual(payload["ipd_admissions"], [])

    def test_reports_carry_opd_ipd(self):
        self._visit()
        status, payload = self._request(
            "POST", "/api/ipd/admissions",
            {"patient_id": 101, "doctor_id": "D1", "bed_no": 3,
             "ward": "Male"})
        self.assertEqual(status, 200)
        status, payload = self._request(
            "GET", f"/api/reports/analytics?period=daily&date={TODAY}")
        self.assertEqual(status, 200)
        block = payload["report"]["opd_ipd"]
        self.assertEqual(block["opd_total"], 1)
        self.assertEqual(block["opd_waiting"], 1)
        self.assertEqual(block["admissions_current"], 1)
        self.assertEqual(block["beds_occupied"], 1)
        self.assertEqual(block["bed_occupancy_pct"], 10.0)
        # The CSV export carries the same block (raw text, not JSON).
        url = (f"http://127.0.0.1:{self.port}/api/reports/analytics.csv"
               f"?period=daily&date={TODAY}")
        req = urllib.request.Request(
            url, headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as resp:
            csv_text = resp.read().decode("utf-8")
        self.assertIn("OPD / IPD", csv_text)
        self.assertIn("Current admissions", csv_text)


if __name__ == "__main__":
    unittest.main()
