"""Step 14 (Laboratory Management) tests.

Admin keeps a lab test catalogue (starts empty on a fresh install);
tests are ordered for a patient and move Ordered -> Sample Collected
-> Completed, or Cancelled from Ordered / Sample Collected. Each order
freezes the test's price and normal range at order time. Results are
auto-flagged Normal / High / Low when the value is numeric and the
range parses as "low-high"; a non-numeric value still saves with a
blank flag. Roles: Admin manages the catalogue and orders anyone;
a Doctor orders / enters results only for their OWN patients and
never collects a sample; a Receptionist collects samples and views,
but never orders or enters results. The API tests run against the
real HTTP server (the TestServerAPI harness pattern from
test_server.py / test_discharge_prescription.py).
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


def _seed(h):
    """Two doctors, two patients, one appointment under D1, and two
    catalogue tests (Blood Sugar 70-110 mg/dL at Rs 800, CBC at
    Rs 1500 with a non-numeric range)."""
    h.add_doctor("D1", "Dr. Tariq", "Cardiology", 2500)
    h.add_doctor("D2", "Dr. Ayesha", "General Medicine", 2000)
    h.add_patient(101, "Ali Khan", 32, "Fever", phone="0300-1111111",
                  gender="Male")
    h.add_patient(102, "Fatima Noor", 28, "Cough", phone="0300-2222222",
                  gender="Female")
    token = h.book_appointment("D1", 101, appt_date="2026-11-29",
                               appt_time="09:00")
    # book_appointment returns the queue token ("N-1"); the APT ID
    # ("APT-0001") is what lab orders link to.
    apt_id = h.get_appointment("D1", token)["apt_id"]
    sugar = h.add_lab_test("Blood Sugar (Fasting)", "Blood", 800,
                           "70-110 mg/dL")
    cbc = h.add_lab_test("Complete Blood Count", "Blood", 1500,
                         "See report")
    return token, apt_id, sugar, cbc


class TestLaboratoryCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        self.token, self.apt_id, self.sugar, self.cbc = _seed(self.h)

    def test_catalogue_starts_empty(self):
        self.assertEqual(Hospital().list_lab_tests(), [])
        self.assertEqual(self.h.get_lab_test(999), None)

    def test_add_edit_delete_catalogue(self):
        tests = self.h.list_lab_tests()
        self.assertEqual(len(tests), 2)
        self.assertEqual(tests[0]["name"], "Blood Sugar (Fasting)")
        self.assertEqual(tests[0]["category"], "Blood")
        self.assertEqual(tests[0]["price"], 800)
        self.assertEqual(tests[0]["normal_range"], "70-110 mg/dL")
        edited = self.h.edit_lab_test(
            self.sugar["id"], name="Fasting Blood Sugar", price=900)
        self.assertEqual(edited["name"], "Fasting Blood Sugar")
        self.assertEqual(edited["price"], 900)
        self.assertEqual(edited["category"], "Blood")  # untouched
        self.assertEqual(
            self.h.get_lab_test(self.sugar["id"])["price"], 900)
        # Filtering by category.
        self.assertEqual(
            len(self.h.list_lab_tests(category="Blood")), 2)
        self.assertEqual(
            self.h.list_lab_tests(category="Imaging"), [])
        # Delete the never-ordered test; the catalogue shrinks.
        self.h.delete_lab_test(self.cbc["id"])
        self.assertEqual(len(self.h.list_lab_tests()), 1)
        self.assertIsNone(self.h.get_lab_test(self.cbc["id"]))
        # Unknown test ids are plain errors.
        with self.assertRaises(ValueError):
            self.h.edit_lab_test(999, name="Nope")
        with self.assertRaises(ValueError):
            self.h.delete_lab_test(999)

    def test_add_lab_test_validation(self):
        with self.assertRaises(ValueError):
            self.h.add_lab_test("", "Blood", 100)
        with self.assertRaises(ValueError):
            self.h.add_lab_test("   ", "Blood", 100)
        with self.assertRaises(ValueError):
            self.h.add_lab_test("X-Ray", "Blood", -50)
        with self.assertRaises(ValueError):
            self.h.add_lab_test("X-Ray", "Blood", 10.5)
        with self.assertRaises(ValueError):
            self.h.add_lab_test("X-Ray", "Alien", 100)
        # A price given as a string of digits is accepted.
        test = self.h.add_lab_test("X-Ray Chest", "Imaging", "1200",
                                   "Normal")
        self.assertEqual(test["price"], 1200)
        # Notes are optional.
        self.assertEqual(test["notes"], "")

    def test_delete_test_refused_when_ordered(self):
        orders = self.h.order_lab_tests(
            101, [self.sugar["id"]], "D1", role="Admin")
        self.assertEqual(len(orders), 1)
        with self.assertRaises(ValueError):
            self.h.delete_lab_test(self.sugar["id"])
        # The other test is still deletable.
        self.h.delete_lab_test(self.cbc["id"])
        self.assertEqual(len(self.h.list_lab_tests()), 1)

    def test_order_flow_statuses(self):
        orders = self.h.order_lab_tests(
            101, [self.sugar["id"], self.cbc["id"]], "D1",
            apt_id=self.apt_id, ordered_by="admin", role="Admin")
        self.assertEqual(len(orders), 2)
        self.assertEqual(orders[0]["status"], "Ordered")
        self.assertEqual(orders[0]["price"], 800)  # frozen at order
        self.assertEqual(orders[0]["patient_name"], "Ali Khan")
        self.assertEqual(orders[0]["doctor_name"], "Dr. Tariq")
        self.assertEqual(orders[0]["apt_id"], self.apt_id)
        self.assertEqual(orders[0]["ordered_by"], "admin")
        self.assertTrue(orders[0]["ordered_at"])
        oid = orders[0]["id"]
        collected = self.h.collect_lab_order(
            oid, collected_by="recep", role="Receptionist")
        self.assertEqual(collected["status"], "Sample Collected")
        self.assertEqual(collected["collected_by"], "recep")
        done = self.h.enter_lab_result(
            oid, "98", "mg/dL", result_by="admin", role="Admin")
        self.assertEqual(done["status"], "Completed")
        self.assertEqual(done["result_value"], "98")
        self.assertEqual(done["result_unit"], "mg/dL")
        self.assertEqual(done["flag"], "Normal")
        self.assertEqual(done["result_by"], "admin")
        # The other order is still just Ordered.
        self.assertEqual(
            self.h.get_lab_order(orders[1]["id"])["status"], "Ordered")
        # list_lab_orders: newest first, filterable by status.
        all_orders = self.h.list_lab_orders()
        self.assertEqual(len(all_orders), 2)
        self.assertEqual(
            len(self.h.list_lab_orders(status="Completed")), 1)
        self.assertEqual(
            len(self.h.list_lab_orders(status="Ordered")), 1)
        self.assertEqual(
            len(self.h.list_lab_orders(patient_id=101)), 2)
        self.assertEqual(
            self.h.list_lab_orders(patient_id=102), [])

    def test_order_validation(self):
        with self.assertRaises(ValueError):
            self.h.order_lab_tests(999, [self.sugar["id"]], "D1")
        with self.assertRaises(ValueError):
            self.h.order_lab_tests(101, [999], "D1")
        with self.assertRaises(ValueError):
            self.h.order_lab_tests(101, [], "D1")
        with self.assertRaises(ValueError):
            self.h.order_lab_tests(101, [self.sugar["id"]], "D9")
        with self.assertRaises(ValueError):
            self.h.order_lab_tests(101, [self.sugar["id"]], "D1",
                                   apt_id="APT-9999")
        with self.assertRaises(ValueError):
            self.h.collect_lab_order(999, role="Admin")
        with self.assertRaises(ValueError):
            self.h.enter_lab_result(999, "5", role="Admin")
        with self.assertRaises(ValueError):
            self.h.cancel_lab_order(999, role="Admin")
        self.assertIsNone(self.h.get_lab_order(999))

    def test_order_roles(self):
        # Admin orders for anyone.
        orders = self.h.order_lab_tests(
            101, [self.sugar["id"]], "D1", role="Admin")
        self.assertEqual(len(orders), 1)
        # The owning Doctor orders for their own patient.
        orders = self.h.order_lab_tests(
            101, [self.cbc["id"]], "D1", role="Doctor",
            user_doctor_id="D1")
        self.assertEqual(len(orders), 1)
        # Another Doctor cannot order for Ali (D1's patient).
        with self.assertRaises(PermissionError):
            self.h.order_lab_tests(
                101, [self.sugar["id"]], "D2", role="Doctor",
                user_doctor_id="D2")
        # A Doctor cannot order for a patient with no appointment
        # under them at all (Fatima has none).
        with self.assertRaises(PermissionError):
            self.h.order_lab_tests(
                102, [self.sugar["id"]], "D1", role="Doctor",
                user_doctor_id="D1")
        # A Receptionist cannot order.
        with self.assertRaises(PermissionError):
            self.h.order_lab_tests(
                101, [self.sugar["id"]], "D1", role="Receptionist")
        # A Doctor user with no linked doctor follows the same
        # rule as discharge / prescriptions: no link, no
        # restriction — the order goes through.
        orders = self.h.order_lab_tests(
            101, [self.sugar["id"]], "D1", role="Doctor")
        self.assertEqual(len(orders), 1)

    def _ordered(self, test_id=None):
        orders = self.h.order_lab_tests(
            101, [test_id or self.sugar["id"]], "D1", role="Admin")
        return orders[0]

    def test_result_flagging(self):
        # High, Low and Normal against "70-110 mg/dL".
        for value, flag in (("150", "High"), ("50", "Low"),
                            ("98", "Normal"), ("70", "Normal"),
                            ("110", "Normal"), ("110.0", "Normal"),
                            ("69.9", "Low")):
            order = self._ordered()
            self.h.collect_lab_order(order["id"], role="Admin")
            done = self.h.enter_lab_result(order["id"], value, "mg/dL",
                                           role="Admin")
            self.assertEqual(done["flag"], flag,
                             f"value {value} should flag {flag}")
            self.assertEqual(done["status"], "Completed")
        # An en-dash range parses the same way.
        dash = self.h.add_lab_test("Sugar 2", "Blood", 100,
                                   "70\u2013110 mg/dL")
        order = self._ordered(dash["id"])
        self.h.collect_lab_order(order["id"], role="Admin")
        self.assertEqual(
            self.h.enter_lab_result(order["id"], "200", "mg/dL",
                                    role="Admin")["flag"], "High")
        # "70 to 110" parses too.
        wordy = self.h.add_lab_test("Sugar 3", "Blood", 100,
                                    "70 to 110 mg/dL")
        order = self._ordered(wordy["id"])
        self.h.collect_lab_order(order["id"], role="Admin")
        self.assertEqual(
            self.h.enter_lab_result(order["id"], "80", "mg/dL",
                                    role="Admin")["flag"], "Normal")
        # A non-numeric value still saves, with a blank flag.
        order = self._ordered()
        self.h.collect_lab_order(order["id"], role="Admin")
        done = self.h.enter_lab_result(order["id"], "Negative", "",
                                       remarks="No sugar in urine",
                                       role="Admin")
        self.assertEqual(done["status"], "Completed")
        self.assertEqual(done["result_value"], "Negative")
        self.assertEqual(done["flag"], "")
        self.assertEqual(done["result_remarks"], "No sugar in urine")
        # A non-numeric range (CBC: "See report") also saves
        # without a flag.
        order = self._ordered(self.cbc["id"])
        self.h.collect_lab_order(order["id"], role="Admin")
        done = self.h.enter_lab_result(order["id"], "12.5", "g/dL",
                                       role="Admin")
        self.assertEqual(done["status"], "Completed")
        self.assertEqual(done["flag"], "")
        # An empty result value is refused.
        order = self._ordered()
        self.h.collect_lab_order(order["id"], role="Admin")
        with self.assertRaises(ValueError):
            self.h.enter_lab_result(order["id"], "   ", role="Admin")

    def test_result_needs_sample_collected(self):
        order = self._ordered()
        # Cannot enter a result before the sample is collected.
        with self.assertRaises(ValueError):
            self.h.enter_lab_result(order["id"], "98", "mg/dL",
                                    role="Admin")

    def test_completed_order_cannot_be_reedited(self):
        order = self._ordered()
        self.h.collect_lab_order(order["id"], role="Admin")
        self.h.enter_lab_result(order["id"], "98", "mg/dL", role="Admin")
        # No second result, no re-collect, no cancel afterwards.
        with self.assertRaises(ValueError):
            self.h.enter_lab_result(order["id"], "120", "mg/dL",
                                    role="Admin")
        with self.assertRaises(ValueError):
            self.h.collect_lab_order(order["id"], role="Admin")
        with self.assertRaises(ValueError):
            self.h.cancel_lab_order(order["id"], role="Admin")
        self.assertEqual(
            self.h.get_lab_order(order["id"])["status"], "Completed")

    def test_cancelled_order_cannot_take_results(self):
        order = self._ordered()
        cancelled = self.h.cancel_lab_order(
            order["id"], cancelled_by="admin", role="Admin")
        self.assertEqual(cancelled["status"], "Cancelled")
        self.assertEqual(cancelled["cancelled_by"], "admin")
        self.assertTrue(cancelled["cancelled_at"])
        with self.assertRaises(ValueError):
            self.h.collect_lab_order(order["id"], role="Admin")
        with self.assertRaises(ValueError):
            self.h.enter_lab_result(order["id"], "98", "mg/dL",
                                    role="Admin")
        with self.assertRaises(ValueError):
            self.h.cancel_lab_order(order["id"], role="Admin")
        # A cancel from Sample Collected works too.
        order2 = self._ordered()
        self.h.collect_lab_order(order2["id"], role="Receptionist")
        self.assertEqual(
            self.h.cancel_lab_order(order2["id"], role="Admin")["status"],
            "Cancelled")

    def test_collect_and_result_roles(self):
        order = self._ordered()
        # A Doctor cannot collect a sample at all.
        with self.assertRaises(PermissionError):
            self.h.collect_lab_order(order["id"], role="Doctor")
        # A Receptionist can collect, but cannot enter a result.
        self.h.collect_lab_order(order["id"], role="Receptionist")
        with self.assertRaises(PermissionError):
            self.h.enter_lab_result(order["id"], "98", "mg/dL",
                                    role="Receptionist")
        # The ordering Doctor can enter the result...
        self.h.enter_lab_result(order["id"], "98", "mg/dL", role="Doctor",
                                user_doctor_id="D1")
        # ...but another Doctor cannot.
        order2 = self._ordered()
        self.h.collect_lab_order(order2["id"], role="Admin")
        with self.assertRaises(PermissionError):
            self.h.enter_lab_result(order2["id"], "98", "mg/dL",
                                    role="Doctor", user_doctor_id="D2")
        with self.assertRaises(PermissionError):
            self.h.cancel_lab_order(order2["id"], role="Doctor",
                                    user_doctor_id="D2")
        # ...while the ordering Doctor can cancel.
        self.assertEqual(
            self.h.cancel_lab_order(order2["id"], role="Doctor",
                                    user_doctor_id="D1")["status"],
            "Cancelled")

    def test_price_and_range_frozen_at_order_time(self):
        order = self._ordered()
        # The catalogue price and range change afterwards...
        self.h.edit_lab_test(self.sugar["id"], price=1200,
                             normal_range="70-200 mg/dL")
        # ...but the old order keeps what it was ordered with,
        # and the flag uses the FROZEN range (150 is High vs
        # 70-110, even though the catalogue now says 70-200).
        self.assertEqual(
            self.h.get_lab_order(order["id"])["price"], 800)
        self.assertEqual(
            self.h.get_lab_order(order["id"])["normal_range"],
            "70-110 mg/dL")
        self.h.collect_lab_order(order["id"], role="Admin")
        done = self.h.enter_lab_result(order["id"], "150", "mg/dL",
                                       role="Admin")
        self.assertEqual(done["flag"], "High")
        # A NEW order gets the new price and range.
        new_order = self._ordered()
        self.assertEqual(new_order["price"], 1200)
        self.assertEqual(new_order["normal_range"], "70-200 mg/dL")

    def test_lab_summary_and_report(self):
        today = datetime.date.today().isoformat()
        # One completed (Rs 800), one cancelled, one still ordered.
        o1 = self._ordered()
        self.h.collect_lab_order(o1["id"], role="Admin")
        self.h.enter_lab_result(o1["id"], "98", "mg/dL", role="Admin")
        o2 = self._ordered(self.cbc["id"])
        self.h.cancel_lab_order(o2["id"], role="Admin")
        self._ordered()
        summary = self.h.lab_summary(today, today)
        self.assertEqual(summary["ordered"], 1)
        self.assertEqual(summary["collected"], 0)
        self.assertEqual(summary["completed"], 1)
        self.assertEqual(summary["cancelled"], 1)
        self.assertEqual(summary["revenue"], 800)  # only Completed
        # The appointment report carries the same lab block.
        report = self.h.appointment_report(period="daily", date=today)
        self.assertEqual(report["lab"], summary)
        # A Doctor only sees their own doctor's lab figures.
        self.assertEqual(
            self.h.lab_summary(today, today, doctor_id="D2"),
            {"ordered": 0, "collected": 0, "completed": 0,
             "cancelled": 0, "revenue": 0})
        # The CSV carries the lab rows too (the label holds a
        # comma, so the CSV writer quotes it).
        csv_text = self.h.report_to_csv(report)
        self.assertIn("Lab tests ordered,1", csv_text)
        self.assertIn('"Lab revenue (Completed, Rs)",800', csv_text)

    def test_persistence_across_restart(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h1 = Hospital(db_path=path)
            _seed(h1)
            orders = h1.order_lab_tests(101, [1], "D1", role="Admin")
            h1.collect_lab_order(orders[0]["id"], role="Admin")
            h1.enter_lab_result(orders[0]["id"], "150", "mg/dL",
                                role="Admin")
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_lab_tests()), 2)
            self.assertEqual(h2.get_lab_test(1)["name"],
                             "Blood Sugar (Fasting)")
            saved = h2.get_lab_order(orders[0]["id"])
            self.assertEqual(saved["status"], "Completed")
            self.assertEqual(saved["result_value"], "150")
            self.assertEqual(saved["flag"], "High")
            self.assertEqual(saved["price"], 800)
            # A Completed order still cannot be re-edited after
            # the restart.
            with self.assertRaises(ValueError):
                h2.enter_lab_result(orders[0]["id"], "90", "mg/dL",
                                    role="Admin")
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_lab_orders_table_without_cancel_columns_migrates(self):
        """A hospital.db from the first Step 14 build — lab_orders
        WITHOUT cancelled_by / cancelled_at — opens fine: the
        columns are added on connect (the database.py migration
        pattern) and cancelling records who/when, surviving a
        restart."""
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            conn = sqlite3.connect(path)
            conn.executescript(SCHEMA)
            conn.execute(
                "CREATE TABLE lab_tests(id INTEGER PRIMARY KEY,"
                " name TEXT NOT NULL,"
                " category TEXT NOT NULL DEFAULT 'Other',"
                " price INTEGER NOT NULL DEFAULT 0,"
                " normal_range TEXT NOT NULL DEFAULT '',"
                " notes TEXT NOT NULL DEFAULT '')")
            conn.execute(
                "CREATE TABLE lab_orders(id INTEGER PRIMARY KEY,"
                " patient_id INTEGER NOT NULL,"
                " patient_name TEXT NOT NULL,"
                " doctor_id TEXT NOT NULL, doctor_name TEXT NOT NULL,"
                " apt_id TEXT, test_id INTEGER NOT NULL,"
                " test_name TEXT NOT NULL, category TEXT NOT NULL,"
                " price INTEGER NOT NULL,"
                " normal_range TEXT NOT NULL DEFAULT '',"
                " date TEXT NOT NULL, ordered_at TEXT NOT NULL,"
                " status TEXT NOT NULL DEFAULT 'Ordered',"
                " ordered_by TEXT, collected_by TEXT,"
                " collected_at TEXT, result_value TEXT,"
                " result_unit TEXT, result_remarks TEXT,"
                " result_by TEXT, result_at TEXT, flag TEXT)")
            conn.execute(
                "INSERT INTO lab_orders(id, patient_id, patient_name,"
                " doctor_id, doctor_name, test_id, test_name, category,"
                " price, normal_range, date, ordered_at, status)"
                " VALUES (1, 101, 'Ali Khan', 'D1', 'Dr. Tariq', 1,"
                " 'Blood Sugar (Fasting)', 'Blood', 800,"
                " '70-110 mg/dL', '2026-11-29', '2026-11-29T10:00:00',"
                " 'Ordered')")
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('initialized', '1')")
            conn.commit()
            conn.close()
            h = Hospital(db_path=path)
            self.assertEqual(len(h.list_lab_orders()), 1)
            self.assertEqual(h.get_lab_order(1)["flag"], "")
            cancelled = h.cancel_lab_order(1, cancelled_by="admin",
                                           role="Admin")
            self.assertEqual(cancelled["status"], "Cancelled")
            self.assertEqual(cancelled["cancelled_by"], "admin")
            self.assertTrue(cancelled["cancelled_at"])
            h2 = Hospital(db_path=path)
            self.assertEqual(
                h2.get_lab_order(1)["cancelled_by"], "admin")
            self.assertTrue(h2.get_lab_order(1)["cancelled_at"])
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_old_data_still_loads(self):
        """A database from before Step 14 (no lab tables at all)
        opens fine and the lab tables start empty."""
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
            self.assertEqual(h.list_lab_tests(), [])
            test = h.add_lab_test("Urine Routine", "Urine", 600,
                                  "Normal")
            self.assertEqual(test["id"], 1)
            h2 = Hospital(db_path=path)
            self.assertEqual(len(h2.list_lab_tests()), 1)
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestServerLaboratory(unittest.TestCase):
    """Step 14 over HTTP: catalogue / order / collect / result /
    cancel endpoints, the patient-detail payload, reports and
    role rules."""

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
        self.token, self.apt_id, self.sugar, self.cbc = _seed(
            server.hospital)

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

    def _order(self, cookie=None, test_ids=None):
        return self._request(
            "POST", "/api/patients/101/lab-orders",
            {"test_ids": test_ids or [self.sugar["id"]],
             "doctor_id": "D1"}, cookie=cookie)

    def test_catalogue_endpoints(self):
        status, payload = self._request("GET", "/api/lab/tests")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["tests"]), 2)
        # Every role may read the catalogue.
        status, payload = self._request(
            "GET", "/api/lab/tests", cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        # Add as Admin.
        status, payload = self._request(
            "POST", "/api/lab/tests",
            {"name": "Urine Routine", "category": "Urine", "price": 600,
             "normal_range": "Normal"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["test"]["name"], "Urine Routine")
        tid = payload["test"]["id"]
        # Edit as Admin.
        status, payload = self._request(
            "POST", f"/api/lab/tests/{tid}", {"price": 700})
        self.assertEqual(status, 200)
        self.assertEqual(payload["test"]["price"], 700)
        # A Receptionist cannot add or edit or delete.
        status, payload = self._request(
            "POST", "/api/lab/tests", {"name": "Nope", "price": 1},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/lab/tests/{tid}", {"price": 1},
            cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "DELETE", f"/api/lab/tests/{tid}", cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # Delete the never-ordered test as Admin.
        status, payload = self._request(
            "DELETE", f"/api/lab/tests/{tid}")
        self.assertEqual(status, 200)
        # Order the sugar test, then its delete is refused.
        status, payload = self._order()
        self.assertEqual(status, 200)
        status, payload = self._request(
            "DELETE", f"/api/lab/tests/{self.sugar['id']}")
        self.assertEqual(status, 400)
        # Unknown test id.
        status, payload = self._request("POST", "/api/lab/tests/999",
                                        {"price": 1})
        self.assertEqual(status, 400)
        status, payload = self._request("DELETE", "/api/lab/tests/999")
        self.assertEqual(status, 400)

    def test_catalogue_validation_api(self):
        status, payload = self._request(
            "POST", "/api/lab/tests", {"name": "", "price": 100})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/lab/tests", {"name": "X", "price": -5})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/lab/tests", {"name": "X", "price": "abc"})
        self.assertEqual(status, 400)

    def test_order_endpoints(self):
        status, payload = self._order(
            test_ids=[self.sugar["id"], self.cbc["id"]])
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["lab_orders"]), 2)
        oid = payload["lab_orders"][0]["id"]
        self.assertEqual(payload["lab_orders"][0]["status"], "Ordered")
        # The patient's own lab-orders list.
        status, payload = self._request(
            "GET", "/api/patients/101/lab-orders")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["lab_orders"]), 2)
        # The all-orders list + search + status filter.
        status, payload = self._request("GET", "/api/lab-orders")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["lab_orders"]), 2)
        status, payload = self._request("GET", "/api/lab-orders?q=sugar")
        self.assertEqual(len(payload["lab_orders"]), 1)
        status, payload = self._request(
            "GET", "/api/lab-orders?q=ali")
        self.assertEqual(len(payload["lab_orders"]), 2)
        status, payload = self._request(
            "GET", "/api/lab-orders?status=Completed")
        self.assertEqual(len(payload["lab_orders"]), 0)
        # One order by id.
        status, payload = self._request("GET", f"/api/lab-orders/{oid}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_order"]["test_name"],
                         "Blood Sugar (Fasting)")
        # The patient detail carries lab_orders too.
        status, payload = self._request("GET", "/api/patients/101")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["lab_orders"]), 2)
        # Unknown ids.
        status, payload = self._request("GET", "/api/lab-orders/999")
        self.assertEqual(status, 404)
        status, payload = self._request(
            "GET", "/api/patients/999/lab-orders")
        self.assertEqual(status, 404)

    def test_order_validation_api(self):
        status, payload = self._request(
            "POST", "/api/patients/999/lab-orders",
            {"test_ids": [self.sugar["id"]], "doctor_id": "D1"})
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/patients/101/lab-orders",
            {"test_ids": [999], "doctor_id": "D1"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/101/lab-orders",
            {"test_ids": [], "doctor_id": "D1"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/101/lab-orders",
            {"test_ids": [self.sugar["id"]]})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/patients/101/lab-orders",
            {"test_ids": [self.sugar["id"]], "doctor_id": "D9"})
        self.assertEqual(status, 400)

    def test_order_flow_endpoints(self):
        status, payload = self._order()
        oid = payload["lab_orders"][0]["id"]
        # A result before the sample is collected is refused.
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "98", "unit": "mg/dL"})
        self.assertEqual(status, 400)
        # Collect as Receptionist, result as Admin (flag: High).
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/collect", {},
            cookie=self.recep_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_order"]["status"],
                         "Sample Collected")
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "150", "unit": "mg/dL"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_order"]["status"], "Completed")
        self.assertEqual(payload["lab_order"]["flag"], "High")
        self.assertIn("High", payload["message"])
        # A Completed order cannot be collected, re-resulted or
        # cancelled.
        for action in ("collect", "cancel"):
            status, payload = self._request(
                "POST", f"/api/lab-orders/{oid}/{action}", {})
            self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "90", "unit": "mg/dL"})
        self.assertEqual(status, 400)
        # Cancel from Ordered works; a cancelled order takes no
        # result and no second cancel.
        status, payload = self._order(test_ids=[self.cbc["id"]])
        oid2 = payload["lab_orders"][0]["id"]
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid2}/cancel", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_order"]["status"], "Cancelled")
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid2}/result",
            {"value": "5", "unit": "g/dL"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid2}/cancel", {})
        self.assertEqual(status, 400)
        # Unknown order id.
        status, payload = self._request(
            "POST", "/api/lab-orders/999/collect", {})
        self.assertEqual(status, 400)

    def test_lab_roles_api(self):
        # Receptionist cannot order.
        status, payload = self._order(cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        # doc2 cannot order for Ali (D1's patient).
        status, payload = self._order(cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # doc1 can order under D1.
        status, payload = self._order(cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        oid = payload["lab_orders"][0]["id"]
        # A Doctor cannot collect a sample.
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/collect", {},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # Collect as Admin, then: a Receptionist cannot enter a
        # result, doc2 cannot either, doc1 can.
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/collect", {})
        self.assertEqual(status, 200)
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "98", "unit": "mg/dL"}, cookie=self.recep_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "98", "unit": "mg/dL"}, cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "POST", f"/api/lab-orders/{oid}/result",
            {"value": "98", "unit": "mg/dL"}, cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_order"]["flag"], "Normal")
        # doc2 cannot even READ doc1's order, and sees no lab
        # orders for Ali.
        status, payload = self._request(
            "GET", f"/api/lab-orders/{oid}", cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        status, payload = self._request(
            "GET", "/api/patients/101/lab-orders", cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_orders"], [])
        status, payload = self._request(
            "GET", "/api/lab-orders", cookie=self.doc2_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["lab_orders"], [])

    def test_reports_include_lab(self):
        today = datetime.date.today().isoformat()
        status, payload = self._order()
        oid = payload["lab_orders"][0]["id"]
        self._request("POST", f"/api/lab-orders/{oid}/collect", {})
        self._request("POST", f"/api/lab-orders/{oid}/result",
                      {"value": "98", "unit": "mg/dL"})
        status, payload = self._order(test_ids=[self.cbc["id"]])
        oid2 = payload["lab_orders"][0]["id"]
        self._request("POST", f"/api/lab-orders/{oid2}/cancel", {})
        status, payload = self._request(
            "GET", f"/api/reports/analytics?period=daily&date={today}")
        self.assertEqual(status, 200)
        lab = payload["report"]["lab"]
        self.assertEqual(lab["completed"], 1)
        self.assertEqual(lab["cancelled"], 1)
        self.assertEqual(lab["ordered"], 0)
        self.assertEqual(lab["revenue"], 800)
        # The CSV and PDF exports carry the same lab block.
        url = f"http://127.0.0.1:{self.port}/api/reports/analytics.csv?period=daily&date={today}"
        req = urllib.request.Request(
            url, headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as resp:
            csv_text = resp.read().decode("utf-8")
        self.assertIn("Lab tests ordered,0", csv_text)
        self.assertIn('"Lab revenue (Completed, Rs)",800', csv_text)
        url = f"http://127.0.0.1:{self.port}/api/reports/analytics.pdf?period=daily&date={today}"
        req = urllib.request.Request(
            url, headers={"Cookie": self.cookie})
        with urllib.request.urlopen(req) as resp:
            pdf = resp.read()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"%%EOF", pdf)

    def test_unauthenticated_is_401(self):
        for method, path, body in (
                ("GET", "/api/lab/tests", None),
                ("POST", "/api/lab/tests",
                 {"name": "X", "price": 1}),
                ("DELETE", "/api/lab/tests/1", None),
                ("POST", "/api/patients/101/lab-orders",
                 {"test_ids": [1], "doctor_id": "D1"}),
                ("GET", "/api/patients/101/lab-orders", None),
                ("GET", "/api/lab-orders", None),
                ("GET", "/api/lab-orders/1", None),
                ("POST", "/api/lab-orders/1/collect", {}),
                ("POST", "/api/lab-orders/1/result", {"value": "1"}),
                ("POST", "/api/lab-orders/1/cancel", {})):
            status, payload = self._request(method, path, body, cookie="")
            self.assertEqual(status, 401, f"{method} {path}")


if __name__ == "__main__":
    unittest.main()
