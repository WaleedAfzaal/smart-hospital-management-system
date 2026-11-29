"""Step 19 (OPD Display Screen) tests.

The waiting-room TV screen shows, per doctor, which token is being
served now and which tokens are next — and the receptionist calls the
next token from the counter. Appointments already carry Emergency E-
/ Normal N- tokens and seven statuses; Call Next takes the next
waiting appointment (Emergency first, then earliest time, then token
order) and moves it to In Progress.

Privacy: the public queue endpoint (GET /api/display/queue) needs NO
login — a TV screen cannot log in — so it returns ONLY token +
patient FIRST name per doctor (no phone, no full name, no age, no
fee, no bills). Call Next / Call Again / Complete stay behind login:
Admin and Receptionist for any doctor, Doctor only for their own
queue. The API tests run against the real HTTP server (the
TestServerAPI harness pattern from test_server.py / test_wards.py).
"""

import datetime
import json
import os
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

TODAY = datetime.date.today().isoformat()
TOMORROW = (datetime.date.today()
            + datetime.timedelta(days=1)).isoformat()


def _setup_hospital(h):
    """Two doctors + four patients + three appointments for D1 today:
    N-1 (Ali, General, 09:00), E-2 (Sara, Emergency, 10:00),
    N-3 (Ahmed, General, 09:30). Call order is E-2, N-1, N-3."""
    h.add_doctor("D1", "Dr. Tariq", "General Medicine", 2000)
    h.add_doctor("D2", "Dr. Ayesha", "Cardiology", 2500)
    h.add_patient(101, "Ali Khan", 30, "Fever")
    h.add_patient(102, "Sara Ahmed", 25, "Typhoid")
    h.add_patient(103, "Ahmed Raza", 40, "Cough")
    h.add_patient(104, "Bilal Hussain", 35, "Headache")
    assert h.book_appointment("D1", 101, appt_type="General",
                              appt_time="09:00") == "N-1"
    assert h.book_appointment("D1", 102, appt_type="Emergency",
                              appt_time="10:00") == "E-2"
    assert h.book_appointment("D1", 103, appt_type="General",
                              appt_time="09:30") == "N-3"


class TestOpdDisplayCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        _setup_hospital(self.h)

    def test_display_queue_order_and_shape(self):
        queue = self.h.display_queue()
        self.assertEqual(len(queue), 2)
        d1 = queue[0]
        self.assertEqual(d1["doctor_id"], "D1")
        self.assertEqual(d1["doctor_name"], "Dr. Tariq")
        self.assertEqual(d1["department"], "General Medicine")
        self.assertIsNone(d1["now_serving"])
        # Emergency first, then earliest time, then token order.
        self.assertEqual([a["token"] for a in d1["next"]],
                         ["E-2", "N-1", "N-3"])
        self.assertEqual(d1["waiting_count"], 3)
        d2 = queue[1]
        self.assertEqual(d2["doctor_id"], "D2")
        self.assertIsNone(d2["now_serving"])
        self.assertEqual(d2["next"], [])
        self.assertEqual(d2["waiting_count"], 0)
        # One doctor only.
        only = self.h.display_queue(doctor_id="D2")
        self.assertEqual(len(only), 1)
        self.assertEqual(only[0]["doctor_id"], "D2")
        # Unknown doctor filter: empty list, not a crash.
        self.assertEqual(self.h.display_queue(doctor_id="D9"), [])
        with self.assertRaises(ValueError):
            self.h.display_queue(date="not-a-date")

    def test_public_payload_first_name_only(self):
        payload = self.h.display_queue_public()
        self.assertEqual(payload["date"], TODAY)
        self.assertEqual(payload["total_waiting"], 3)
        dump = json.dumps(payload)
        # No private data may ever reach a waiting-room screen.
        self.assertNotIn("Ali Khan", dump)
        self.assertNotIn("Sara Ahmed", dump)
        self.assertNotIn("Ahmed Raza", dump)
        self.assertNotIn('"age"', dump)
        self.assertNotIn('"phone"', dump)
        self.assertNotIn('"fee"', dump)
        self.assertNotIn('"patient_name"', dump)
        self.assertNotIn('"patient_id"', dump)
        # First names only.
        firsts = [n["first_name"] for n in payload["doctors"][0]["next"]]
        self.assertEqual(firsts, ["Sara", "Ali", "Ahmed"])
        self.assertIsNone(payload["doctors"][0]["now_serving"])
        # After a call, now-serving carries token + first name only.
        self.h.call_next("D1", changed_by="recep")
        payload = self.h.display_queue_public()
        self.assertEqual(payload["doctors"][0]["now_serving"],
                         {"token": "E-2", "first_name": "Sara"})
        self.assertEqual(payload["total_waiting"], 2)

    def test_call_next_order_emergency_then_time(self):
        called = self.h.call_next("D1", changed_by="recep")
        self.assertEqual(called["token"], "E-2")
        self.assertEqual(called["status"], "In Progress")
        queue = self.h.display_queue()
        self.assertEqual(queue[0]["now_serving"]["token"], "E-2")
        self.assertEqual([a["token"] for a in queue[0]["next"]],
                         ["N-1", "N-3"])
        # Complete it, then the next call takes the earliest time.
        self.h.update_status("D1", "E-2", "Completed",
                             changed_by="recep")
        called = self.h.call_next("D1", changed_by="recep")
        self.assertEqual(called["token"], "N-1")
        self.h.update_status("D1", "N-1", "Completed",
                             changed_by="recep")
        called = self.h.call_next("D1", changed_by="recep")
        self.assertEqual(called["token"], "N-3")

    def test_call_next_refuses_when_serving(self):
        self.h.call_next("D1", changed_by="recep")
        with self.assertRaises(ValueError):
            self.h.call_next("D1", changed_by="recep")
        # The token is still being served — nothing moved.
        queue = self.h.display_queue()
        self.assertEqual(queue[0]["now_serving"]["token"], "E-2")
        self.assertEqual(queue[0]["now_serving"]["status"], "In Progress")

    def test_call_next_nothing_waiting(self):
        with self.assertRaises(ValueError):
            self.h.call_next("D2", changed_by="recep")
        # After every D1 appointment is finished, nothing is left.
        for token in ("E-2", "N-1", "N-3"):
            self.h.call_next("D1", changed_by="recep")
            self.h.update_status("D1", token, "Completed",
                                 changed_by="recep")
        with self.assertRaises(ValueError):
            self.h.call_next("D1", changed_by="recep")
        with self.assertRaises(ValueError):
            self.h.call_next("D9", changed_by="recep")

    def test_call_again_changes_nothing(self):
        called = self.h.call_next("D1", changed_by="recep")
        before = self.h.appointment_history("D1", "E-2")
        again = self.h.call_again("D1")
        self.assertEqual(again["token"], called["token"])
        self.assertEqual(again["status"], "In Progress")
        # No history row was written by calling again.
        self.assertEqual(self.h.appointment_history("D1", "E-2"), before)
        with self.assertRaises(ValueError):
            self.h.call_again("D2")
        with self.assertRaises(ValueError):
            self.h.call_again("D9")

    def test_call_next_doctor_role_rules(self):
        # A Doctor may only call their own queue.
        with self.assertRaises(PermissionError):
            self.h.call_next("D1", changed_by="doc2", role="Doctor",
                             user_doctor_id="D2")
        with self.assertRaises(PermissionError):
            self.h.call_again("D1", role="Doctor", user_doctor_id="D2")
        called = self.h.call_next("D1", changed_by="doc1",
                                  role="Doctor", user_doctor_id="D1")
        self.assertEqual(called["token"], "E-2")
        # A Doctor with no linked doctor may use any queue — D2 has
        # nobody waiting, so this is a ValueError (not a
        # PermissionError): the role check passed.
        with self.assertRaises(ValueError):
            self.h.call_next("D2", changed_by="doc",
                             role="Doctor", user_doctor_id=None)

    def test_display_excludes_other_days_and_finished(self):
        # Tomorrow's appointment is not in today's queue.
        self.h.book_appointment("D1", 104, appt_type="General",
                                appt_date=TOMORROW, appt_time="09:00")
        # A cancelled appointment is not waiting; a completed one
        # is not waiting either.
        self.h.update_status("D1", "N-3", "Cancelled",
                             changed_by="recep")
        queue = self.h.display_queue()
        self.assertEqual([a["token"] for a in queue[0]["next"]],
                         ["E-2", "N-1"])
        self.assertEqual(queue[0]["waiting_count"], 2)
        self.h.call_next("D1", changed_by="recep")
        self.h.update_status("D1", "E-2", "Completed",
                             changed_by="recep")
        queue = self.h.display_queue()
        self.assertEqual([a["token"] for a in queue[0]["next"]],
                         ["N-1"])
        # Tomorrow's queue has the tomorrow booking, and only that.
        tomorrow = self.h.display_queue(date=TOMORROW)
        self.assertEqual(
            [a["token"] for a in tomorrow[0]["next"]], ["N-4"])

    def test_persistence(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        try:
            h = Hospital(db_path=path)
            _setup_hospital(h)
            h.call_next("D1", changed_by="recep")
            h.save()
            h2 = Hospital(db_path=path)
            queue = h2.display_queue()
            self.assertEqual(queue[0]["now_serving"]["token"], "E-2")
            self.assertEqual(queue[0]["now_serving"]["status"],
                             "In Progress")
            self.assertEqual([a["token"] for a in queue[0]["next"]],
                             ["N-1", "N-3"])
        finally:
            if os.path.exists(path):
                os.remove(path)


class TestOpdDisplayAPI(unittest.TestCase):
    """Step 19 over HTTP: public queue, public TV page, call next /
    again / complete, and role rules."""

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

    def _request_text(self, method: str, path: str,
                      cookie: str | None = None):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8")

    def test_public_queue_no_login(self):
        # The TV screen cannot log in — the queue must work without
        # one, and must carry no private data.
        status, payload = self._request("GET", "/api/display/queue",
                                        cookie="")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["date"], TODAY)
        self.assertEqual(payload["total_waiting"], 3)
        dump = json.dumps(payload)
        self.assertNotIn("Ali Khan", dump)
        self.assertNotIn("Sara Ahmed", dump)
        self.assertNotIn('"age"', dump)
        self.assertNotIn('"phone"', dump)
        self.assertNotIn('"fee"', dump)
        self.assertNotIn('"patient_name"', dump)
        d1 = payload["doctors"][0]
        self.assertEqual(d1["doctor_name"], "Dr. Tariq")
        self.assertIsNone(d1["now_serving"])
        self.assertEqual([n["token"] for n in d1["next"]],
                         ["E-2", "N-1", "N-3"])
        self.assertEqual(d1["next"][0]["first_name"], "Sara")
        # The same payload is served logged in too.
        status, payload = self._request("GET", "/api/display/queue")
        self.assertEqual(status, 200)

    def test_display_html_public(self):
        # The TV page itself loads without a login.
        status, body = self._request_text("GET", "/display.html",
                                          cookie="")
        self.assertEqual(status, 200)
        self.assertIn("City Care Hospital", body)
        self.assertIn("/api/display/queue", body)
        self.assertIn("Now Serving", body)
        # A protected page still needs a login.
        status, body = self._request_text("GET", "/index.html",
                                          cookie="")
        self.assertEqual(status, 200)
        self.assertIn("login", body.lower())

    def test_call_next_api(self):
        # No login: 401.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"},
            cookie="")
        self.assertEqual(status, 401)
        # A Doctor calling another doctor's queue: 403.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)
        # The visit's own Doctor may call it.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"},
            cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["appointment"]["token"], "E-2")
        self.assertEqual(payload["appointment"]["status"], "In Progress")
        # Already serving: 400, nothing moves.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"})
        self.assertEqual(status, 400)
        status, payload = self._request("GET", "/api/display/queue")
        self.assertEqual(payload["doctors"][0]["now_serving"]["token"],
                         "E-2")
        # Unknown doctor / missing doctor: 400.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D9"})
        self.assertEqual(status, 400)
        status, payload = self._request(
            "POST", "/api/display/call-next", {})
        self.assertEqual(status, 400)

    def test_call_again_api(self):
        # Nobody being served yet: 400.
        status, payload = self._request(
            "POST", "/api/display/call-again", {"doctor_id": "D1"})
        self.assertEqual(status, 400)
        self._request("POST", "/api/display/call-next",
                      {"doctor_id": "D1"})
        # Call again: same token, still In Progress.
        status, payload = self._request(
            "POST", "/api/display/call-again", {"doctor_id": "D1"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["appointment"]["token"], "E-2")
        self.assertEqual(payload["appointment"]["status"], "In Progress")
        status, payload = self._request("GET", "/api/display/queue")
        self.assertEqual(payload["doctors"][0]["now_serving"]["token"],
                         "E-2")
        # No login: 401. Another doctor: 403.
        status, payload = self._request(
            "POST", "/api/display/call-again", {"doctor_id": "D1"},
            cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request(
            "POST", "/api/display/call-again", {"doctor_id": "D1"},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)

    def test_complete_api(self):
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"})
        self.assertEqual(status, 200)
        apt_id = payload["appointment"]["apt_id"]
        self.assertTrue(apt_id.startswith("APT-"))
        # Complete by doctor + token.
        status, payload = self._request(
            "POST", "/api/display/complete",
            {"doctor_id": "D1", "token": "E-2"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["appointment"]["status"], "Completed")
        # The next call now takes N-1.
        status, payload = self._request(
            "POST", "/api/display/call-next", {"doctor_id": "D1"})
        self.assertEqual(payload["appointment"]["token"], "N-1")
        # Complete by APT ID.
        status, payload = self._request(
            "POST", "/api/display/complete",
            {"apt_id": payload["appointment"]["apt_id"]})
        self.assertEqual(status, 200)
        self.assertEqual(payload["appointment"]["status"], "Completed")
        # Unknown appointment: 404. Nothing to identify it: 400.
        status, payload = self._request(
            "POST", "/api/display/complete", {"apt_id": "APT-9999"})
        self.assertEqual(status, 404)
        status, payload = self._request(
            "POST", "/api/display/complete", {})
        self.assertEqual(status, 400)
        # No login: 401. Another doctor: 403.
        status, payload = self._request(
            "POST", "/api/display/complete",
            {"doctor_id": "D1", "token": "N-3"}, cookie="")
        self.assertEqual(status, 401)
        status, payload = self._request(
            "POST", "/api/display/complete",
            {"doctor_id": "D1", "token": "N-3"},
            cookie=self.doc2_cookie)
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
