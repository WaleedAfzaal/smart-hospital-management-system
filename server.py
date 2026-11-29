"""Hospital Management System — web server.

Serves the single-page dashboard in web/ and a JSON API backed by the
Hospital class from hospital.py (Ali's file — kept as-is, no changes).

Hospital's methods print instead of returning, so success is determined
from state before/after each call (e.g. pid in patients_map), and the
booking token is computed from the doctor's queue count after enqueue.

Step 1 (SQLite): state is saved to hospital.db on every change and loaded
on startup, so restarting the server no longer resets everything. The
undo stack is session-only and starts empty after a restart.

Step 2 (Login + roles): every API call needs a login (cookie session).
Users live in the same hospital.db file (``users`` table, passwords
hashed — see auth.py). Roles: Admin (everything), Doctor (patients +
own appointments + notes), Receptionist (patients, bookings, beds,
pharmacy). The dashboard page itself ("/" and "/index.html") shows
the login page until you log in.

Step 3 (Billing + Reports): bills are created from booked appointments
(consultation fee first, then extra charges), and the daily report
counts patients/appointments/money for a date. Admin and Receptionist
make and change bills; Doctors can view bills and reports (read-only).
Bills export as CSV from ``GET /api/bills/export``.

Step 4 (Appointment Date & Time): booking takes a date (YYYY-MM-DD,
empty = today) and a time (HH:MM 24-hour, empty = no fixed time) —
both validated, bad values get a 400 with a plain message. Queues show
the scheduled date/time, and ``GET /api/appointments?date=...`` lists
that day's appointments (a Doctor sees only their own doctor's).

Step 5 (Patient Search / Edit / Delete): ``GET /api/patients?name=...``
finds patients by part of their name (case-insensitive, empty list
when nothing matches); ``POST /api/patients/<id>`` edits name/age/
problem (Admin + Receptionist); ``DELETE /api/patients/<id>`` deletes
a patient — Admin only — removing their record, notes and queued
appointments and freeing their bed, while their bills are kept.

Step 6 (Appointment Statuses + History): every appointment carries a
status (Pending by default). ``POST /api/appointments/<doctor>/<token>/status``
changes it (Admin/Receptionist: any status; Doctor: only their own
queue, only Checked In / In Progress / Completed — otherwise 403);
``GET /api/appointments/<doctor>/<token>/history`` reads the recorded
changes (old -> new, who, when). Booking refuses a double booking —
the same doctor, same date, same time, while the existing appointment
is still active — with a 400 that says so plainly. Queue items and
schedule rows now include each appointment's status.

Step 7 (New Dashboard): ``GET /api/dashboard`` now returns the full
dashboard payload — counts (patients, doctors, today's appointments,
free beds, total revenue from Paid bills, pending bills), the monthly
appointment series (this year + rolling last 12 months), the
department split (appointments per doctor specialization), today's
appointments with real statuses, the recent-activity feed (status
changes, registrations, bills, bookings) and the notification count
(pending appointments + unpaid bills). Every number is live data from
hospital.db — nothing is hardcoded.

Step 8 (Book Appointment form): patients carry Father Name, Phone and
Gender (``POST /api/patients`` and the edit endpoint accept them;
``GET /api/patients?name=...`` now matches by ID, name or phone).
Booking takes a Type (General / Follow-up / Emergency — Emergency
books an E- token), a Reason, Notes and a Status (Pending or
Confirmed), and accepts either ``patient_id`` or a ``new_patient``
object to register inline. Every booking gets a unique Appointment
ID (APT-0001, ...) returned with the appointment, and
``GET /api/appointments/slots?doctor_id=...&date=...`` lists that
doctor's booked times for the day.

Step 9 (Appointments table + details page): ``GET
/api/appointments/list`` lists every appointment with server-side
search (patient name, APT ID, token), filters (date, doctor,
department, status), sorting and pagination; ``GET
/api/appointments/by-id/<apt_id>`` returns one appointment with its
patient, doctor, payment status and status history (rows booked
before Step 8 have no APT ID — "D1:N-1", doctor + token, works for
those); ``POST /api/appointments/by-id/<apt_id>/edit`` changes
date/time/type/reason/notes (Admin/Receptionist only — a reschedule
re-runs the double-booking guard, and a type change that flips the
priority changes it in place and re-orders the queue, keeping the
token, the APT ID and the history); the table
exports as CSV (``GET /api/appointments/export.csv``) and as a PDF
(``GET /api/appointments/export.pdf``, pure-Python generator, no
dependencies) — both respect the active filters. A Doctor user linked
to one doctor only ever sees that doctor's appointments.

Step 10 (Appointment Calendar): ``GET /api/appointments/calendar``
lists every appointment in an inclusive date range (defaults: this
month), with doctor/department filters; a Doctor user linked to one
doctor only ever sees that doctor's appointments.

Step 11 (Doctor Availability & Scheduling): ``GET /api/availability``
reads a doctor's working pattern + leave; ``POST /api/availability``
saves it (Admin only) and ``POST /api/availability/clear`` removes
it; ``POST /api/leaves`` adds leave (Admin any doctor, Doctor only
themself) and ``POST /api/leaves/<id>/delete`` removes it; ``GET
/api/holidays`` lists hospital holidays and ``POST /api/holidays``
adds one (Admin only) with ``POST /api/holidays/<id>/delete`` to
remove it. ``GET /api/appointments/slots`` now also returns the
doctor's ``availability`` and the day's ``slots`` (each marked
available or booked) plus an ``unavailable_reason`` when there are no
slots (holiday, leave, not a working day). Booking refuses a slot
outside the doctor's availability with a 400 that says why — checked
before a new patient is registered, so a refused booking never
leaves a stray patient behind.

Step 12 (Notifications + Reports & Analytics): ``GET
/api/notifications`` lists the stored in-app notifications (booking,
cancellation, reschedule, status, reminder, schedule — with ``type``
and ``unread_only`` filters and an ``unread_count``); ``POST
/api/notifications/<id>/read`` marks one read and ``POST
/api/notifications/read-all`` marks them all read. A Doctor user
linked to one doctor only ever sees their own queue's notifications
plus hospital-wide ones. The dashboard bell badge (``GET
/api/dashboard`` ``notification_count``) is the real unread count for
the logged-in user — tomorrow's reminders are generated first, so
the badge never misses one. ``GET /api/reports/analytics`` returns
the daily / weekly / monthly report (totals, by-status, rates,
per-doctor and per-department, revenue from Paid bills, per-day
series, cancelled and no-show lists); ``GET
/api/reports/analytics.csv`` and ``.pdf`` export the same report
(the PDF is the pure-Python generator in ``pdf_export.py``). A Doctor
only ever sees their own queue's figures in reports.

Step 13 (Discharge + Prescriptions): ``POST
/api/patients/<id>/discharge`` discharges a patient — frees their
bed at once and records who/when/why (Admin any patient, Doctor
only their own patients, Receptionist gets 403); unpaid bills are
returned as a warning, never a block. ``GET
/api/patients/<id>/discharge`` reads the discharge history.
``POST /api/patients/<id>/prescriptions`` writes a prescription
(medicines as line items; Admin any doctor, Doctor only their own
patients under their own doctor) and ``GET
/api/patients/<id>/prescriptions`` lists them; ``GET
/api/prescriptions/<id>`` returns one prescription with its items
and dispensed state, and ``POST /api/prescriptions/<id>/dispense``
dispenses it at the pharmacy (Admin/Receptionist only, whole or
item-by-item — a double dispense is refused). The patient detail
(``GET /api/patients/<id>``) also carries the discharge status,
discharge history, prescriptions and the unpaid-bills warning, and
every serialized patient carries a ``discharged`` flag for the
patient-list marker.

Step 14 (Laboratory Management): ``GET /api/lab/tests`` lists the
lab test catalogue (every role) and ``POST /api/lab/tests`` adds a
test, ``POST /api/lab/tests/<id>`` edits one and ``DELETE
/api/lab/tests/<id>`` removes one (Admin only; a test with orders
cannot be deleted). ``POST /api/patients/<id>/lab-orders`` orders
one or more tests for a patient (Admin any patient, Doctor only
their own patients under their own doctor) and ``GET
/api/patients/<id>/lab-orders`` lists them; ``GET
/api/lab-orders`` lists all orders (``?status=``, ``?q=`` search by
patient or test name, ``?doctor_id=``), ``GET
/api/lab-orders/<id>`` returns one order, and ``POST
/api/lab-orders/<id>/collect`` marks the sample collected
(Admin/Receptionist), ``POST /api/lab-orders/<id>/result`` enters
the result and finishes the order (Admin or the ordering Doctor —
a numeric result is auto-flagged Normal / High / Low against the
range frozen into the order), ``POST /api/lab-orders/<id>/cancel``
cancels it (Admin or the ordering Doctor). The patient detail also
carries ``lab_orders``, and the analytics report carries a "lab"
block (ordered / collected / completed / cancelled + lab revenue
from Completed orders) that the CSV and PDF exports include too.

Step 15 (OPD / IPD Management): ``GET /api/opd/visits`` lists OPD
visits (``?patient_id=``, ``?doctor_id=``, ``?status=``, ``?date=``,
``?q=`` search by patient name or reason) and ``GET
/api/opd/visits/<id>`` returns one; ``POST /api/opd/visits``
registers a walk-in visit (Admin + Receptionist for anyone, Doctor
only their own patients under their own doctor) and ``POST
/api/opd/visits/<id>/start`` / ``/complete`` moves it Waiting ->
In Consultation -> Completed (Admin or the visit's own Doctor —
a Receptionist may not), ``/cancel`` cancels it (Admin +
Receptionist + the visit's own Doctor) and ``/bill`` bills a
Completed visit (Admin + Receptionist — the first line is the
consultation fee frozen into the visit, one bill per visit).
``GET /api/ipd/admissions`` lists IPD admissions
(``?patient_id=``, ``?doctor_id=``, ``?status=``, ``?q=`` search by
patient name or ward), ``GET /api/ipd/admissions/<id>`` returns
one, ``POST /api/ipd/admissions`` admits a patient to a bed
(Admin + Receptionist only; the bed must be free and the patient
not already admitted), and ``GET /api/ipd/beds`` shows bed
occupancy (every bed with its occupant, ward and admission).
Discharging an admitted patient goes through the Step 13 discharge
flow — it closes the admission (with the discharge id on it) and
frees the bed. The patient detail also carries ``opd_visits`` and
``ipd_admissions``, and the analytics report carries an "opd_ipd"
block (today's OPD visits by status, current admissions, bed
occupancy %) that the CSV and PDF exports include too.

Step 16 (Staff Management): ``GET /api/staff`` lists the
non-doctor staff (``?q=`` search by name or notes, ``?role=``,
``?shift=``, ``?status=``, ``?department=``) and ``GET
/api/staff/<id>`` returns one; ``POST /api/staff`` adds a member
and ``POST /api/staff/<id>`` edits one (only the given fields
change), while ``DELETE /api/staff/<id>`` removes one — all three
are Admin only (a Doctor or Receptionist gets 403; deleting a
staff member never touches patients, doctors, appointments or
bills). The analytics report carries a "staff" block (total /
active / on leave / left + per-role counts) that the CSV and PDF
exports include too.

Step 17 (Medical Records): ``GET /api/patients/<id>/history``
returns one patient's complete history as a single timeline,
newest first — appointments, OPD visits, IPD admissions, lab
orders + results, prescriptions, discharges, bills, notes and
clinical record entries, aggregated from the real data (nothing
is duplicated); ``GET /api/patients/<id>/medical-records`` lists
that patient's clinical record entries. ``POST
/api/patients/<id>/medical-records`` adds a clinical entry (title
+ details required, type from Consultation / Diagnosis / Lab
Review / Prescription Note / Follow-up / Procedure / Other,
optional link to one appointment or OPD visit), ``POST
/api/medical-records/<id>`` edits one and ``DELETE
/api/medical-records/<id>`` removes one. Viewing a history is
every role (a Doctor only ever sees their OWN patients' history);
adding and editing is Admin + Doctor (a Doctor only for their own
patients, under their own doctor); deleting is Admin only — a
Receptionist never adds, edits or deletes clinical records. The
patient detail also carries a ``history_summary`` (counts per
kind) and the patient's ``medical_records``.

Step 18 (Ward System): every bed belongs to exactly one ward —
``GET /api/wards`` lists the wards with their beds and occupancy
figures, ``GET /api/wards/<id>`` returns one; ``POST /api/wards``
adds a ward (a new ward starts with no beds) and ``POST
/api/wards/<id>`` edits its name / notes, while ``DELETE
/api/wards/<id>`` removes one — only when it has no beds at all.
``POST /api/wards/<id>/beds`` adds a bed (it gets the next free
bed number), ``POST /api/wards/<id>/beds/<bed_no>/move`` moves a
free bed to another ward, and ``DELETE
/api/wards/<id>/beds/<bed_no>`` removes a free bed — an occupied
bed can never be moved or removed. All ward and bed writes are
Admin only (a Doctor or Receptionist gets 403). The five default
wards on a fresh install are General Ward (beds 1-4), Male Ward
(5-6), Female Ward (7-8), Children Ward (9) and ICU (10). Admitting
a patient is now ward-first: ``POST /api/ipd/admissions`` takes
``ward_id`` and the bed must belong to that ward; ``GET
/api/ipd/beds`` now groups the beds by ward with per-ward totals,
and the analytics report's \"opd_ipd\" block carries the same
per-ward breakdown (CSV and PDF exports include it too).

Step 19 (OPD Display Screen): the waiting-room TV screen —
``GET /api/display/queue`` is PUBLIC (no login — a TV screen
cannot log in) and read-only, and returns only what a waiting
room may see: per doctor (name, department) the now-serving
token + the patient's FIRST name, and the next up to 5 waiting
tokens (token + first name + status), plus the total waiting
count — no phone numbers, no full names, no ages, no fees, no
bills. It is the ONLY public endpoint; everything else still
needs a login. ``POST /api/display/call-next`` calls the next
token for a doctor (Emergency first, then earliest time, then
token order — the next waiting appointment moves to In Progress,
recorded in the status history; refused with a 400 while the
doctor is already serving a token or when nobody is waiting),
``POST /api/display/call-again`` re-announces the token being
served without changing its status, and ``POST
/api/display/complete`` completes the token being served (by
APT ID, or by doctor ID + token — the same status change as
elsewhere). All three POSTs need a login: Admin and
Receptionist for any doctor, a Doctor only for their own queue
(403 otherwise). The TV screen itself is ``web/display.html`` —
a standalone page that refreshes itself every 5 seconds from
the public endpoint, with an optional sound toggle (off by
default) that announces a new token in Roman Urdu words through
the browser's own voice.

Step 20 (QR Patient Card): every patient gets a printable card —
hospital name, patient name + ID, age/gender, blood group and
emergency contact, plus a QR code. The QR payload is
``{origin}/patient/<id>`` (built from the request's own Host
header) and carries NO medical data — just the patient ID and the
server address. ``GET /patient/<id>`` redirects (302) to
``/#patient-<id>`` and the dashboard opens that patient's record
after login (the hash is read on load; login.html carries it
through the login). ``GET /api/patients/<id>/qr-card`` returns the
card data + the payload + the QR code as an SVG string (same
viewing rule as the patient record: Admin and Receptionist any
patient, a Doctor only their own patients). The card's print view
is the standalone page ``web/patient-card.html?id=<id>``. The QR
encoder itself is ``qr_code.py`` — a real encoder (byte mode, EC
level M, versions 1-10, Reed-Solomon error correction), pure
standard library, no external QR library.
"""

import argparse
import datetime
import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from auth import AuthStore, can
from hospital import (APPOINTMENT_TYPES, BOOKING_STATUSES, DEFAULT_DB_PATH,
                      Hospital, PriorityQueue, binary_search, bubble_sort,
                      validate_appt_datetime, validate_blood_group,
                      validate_gender, validate_patient_details,
                      validate_phone)
from medical_records import RECORD_TYPES
from notifications import NOTIFICATION_TYPES
from opd_ipd import IPD_ADMISSION_STATUSES, OPD_VISIT_STATUSES
from pdf_export import appointments_pdf, report_pdf
from staff import STAFF_ROLES, STAFF_SHIFTS, STAFF_STATUSES

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
HOST = "127.0.0.1"
PORT = 8000

# Step 1 (SQLite): the server shares the same hospital.db file as the
# CLI, so data added in one shows up in the other and survives restarts.
hospital = Hospital(db_path=DEFAULT_DB_PATH)
state_lock = threading.Lock()

# Step 2 (Login): users live in the same hospital.db file. Sessions are
# random tokens kept in memory (server restart logs everyone out) and
# sent as an HttpOnly cookie. No expiry besides that — this is a
# university project, not production.
auth_store = AuthStore(DEFAULT_DB_PATH)
SESSION_COOKIE = "hms_session"
SESSION_MAX_AGE = 12 * 3600  # 12 hours
_sessions: Dict[str, Dict[str, Any]] = {}
_sessions_lock = threading.Lock()


def _new_session(user: Dict[str, Any]) -> str:
    """Create a login session token for ``user`` and remember it."""
    token = secrets.token_hex(32)
    with _sessions_lock:
        _sessions[token] = {
            "username": user["username"],
            "role": user["role"],
            "doctor_id": user.get("doctor_id"),
            "created": time.time(),
        }
    return token


def _drop_session(token: Optional[str]) -> None:
    if token:
        with _sessions_lock:
            _sessions.pop(token, None)


def _session_token(handler) -> Optional[str]:
    """Read the session token from Authorization header, query string, or Cookie."""
    # 1. Bearer header
    auth_header = handler.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        val = auth_header[7:].strip()
        if val:
            return val

    # 2. Query parameter (?token=...)
    parsed = urllib.parse.urlparse(getattr(handler, "path", ""))
    query = urllib.parse.parse_qs(parsed.query)
    if "token" in query and query["token"]:
        val = query["token"][0].strip()
        if val:
            return val

    # 3. Cookie header
    cookie = handler.headers.get("Cookie", "")
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith(SESSION_COOKIE + "="):
            return part[len(SESSION_COOKIE) + 1:]
    return None


def _session_user(handler) -> Optional[Dict[str, Any]]:
    """The logged-in user for this request, or None if not logged in.

    Returns only the user fields (username, role, doctor_id) — the
    session's internal ``created`` timestamp is never exposed."""
    token = _session_token(handler)
    if not token:
        return None
    with _sessions_lock:
        session = _sessions.get(token)
        if session is None:
            return None
        if time.time() - session["created"] > SESSION_MAX_AGE:
            _sessions.pop(token, None)
            return None
        return {"username": session["username"],
                "role": session["role"],
                "doctor_id": session["doctor_id"]}


# ---------------------------------------------------------------- helpers

def _notes_of(patient: Dict[str, Any]) -> List[str]:
    """Walk a patient's notes LinkedList and return the texts."""
    out: List[str] = []
    node = patient["notes"].head
    while node is not None:
        out.append(node.val)
        node = node.next
    return out


def _queue_items(queue) -> List[str]:
    """Walk a linked-list Queue and return its values in order."""
    out: List[str] = []
    node = queue.front
    while node is not None:
        out.append(node.val)
        node = node.next
    return out


def _serialize_patient(patient: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": patient["id"],
        "name": patient["name"],
        "age": patient["age"],
        "problem": patient["problem"],
        "visits": patient["visits"],
        "notes": _notes_of(patient),
        # Step 8: Father Name, Phone and Gender ("" when not given).
        "father_name": patient.get("father_name") or "",
        "phone": patient.get("phone") or "",
        "gender": patient.get("gender") or "",
        # Step 20: Blood Group + emergency contact ("" when not given).
        "blood_group": patient.get("blood_group") or "",
        "emergency_contact_name":
            patient.get("emergency_contact_name") or "",
        "emergency_contact_phone":
            patient.get("emergency_contact_phone") or "",
        # Step 13: currently discharged (latest event is a discharge
        # and no bed is occupied) — the patient-list marker.
        "discharged": hospital.patient_discharge_status(
            patient["id"])["discharged"],
    }


def _serialize_doctor(doc: Dict[str, Any]) -> Dict[str, Any]:
    # heap rows: (priority, count, token, pid, name, fee, booked date,
    # appt_date, appt_time, status). Sort a copy so the displayed queue
    # is in real service order (Emergency first).
    rows = sorted(doc["queue"].heap, key=lambda r: (r[0], r[1]))
    return {
        "id": doc["id"],
        "name": doc["name"],
        "spec": doc["spec"],
        "fee": doc["fee"],
        "waiting": len(doc["queue"].heap),
        "queue": [
            {
                "token": row[2],
                "patient_id": row[3],
                "patient_name": row[4],
                "fee": row[5],
                "emergency": row[0] == 1,
                "booked_date": row[6] if len(row) > 6 else None,
                "appt_date": row[7] if len(row) > 7 else None,
                "appt_time": row[8] if len(row) > 8 else None,
                # Step 6: every appointment carries its status
                # ("Pending" for rows built before Step 6).
                "status": row[9] if len(row) > 9 and row[9] else "Pending",
                # Step 8: Appointment ID, type, reason, notes
                # (None/"" for rows booked before Step 8).
                "apt_id": row[10] if len(row) > 10 else None,
                "appt_type": row[11] if len(row) > 11 and row[11] else "General",
                "reason": row[12] if len(row) > 12 and row[12] else "",
                "notes": row[13] if len(row) > 13 and row[13] else "",
            }
            for row in rows
        ],
    }


def _shifts() -> List[str]:
    q = hospital.shift_q
    return [q.items[(q.front + i) % q.size] for i in range(q.total)]


def _dashboard() -> Dict[str, Any]:
    """Live stats for the dashboard. The small counts are the same
    keys the old stats strip used (kept so /api/dashboard stays
    compatible); the Step 7 payload — monthly chart series,
    department split, today's list, activity feed, notification
    count — comes from Hospital.dashboard_data() and is all real
    data, never sample numbers."""
    # Step 3: today's money at a glance (bills dated today).
    today = datetime.date.today().isoformat()
    money = hospital.billing.summary_for_date(today)
    waiting = sum(len(doc["queue"].heap)
                  for doc in hospital.doctors_map.values())
    out = {
        "patients": len(hospital.patients_map),
        "doctors": len(hospital.doctors_map),
        "waiting": waiting,
        "free_beds": len(hospital.free_beds()),
        "total_beds": hospital.total_beds(),
        "billed_today": money["billed"],
        "collected_today": money["collected"],
        "unpaid_total": hospital.billing.unpaid_total(),
    }
    # Step 7: full dashboard payload (see Hospital.dashboard_data).
    out.update(hospital.dashboard_data(today))
    return out


def _undo_last() -> Optional[List[Any]]:
    top = hospital.undo_stack.top
    return list(top.val) if top is not None else None


def _state_payload(doctor_id: Optional[str] = None) -> Dict[str, Any]:
    """Everything the UI needs. When ``doctor_id`` is given (a Doctor
    user linked to one doctor), only that doctor's queue is included —
    a Doctor sees their own appointments, not everyone else's. Stats
    always cover the whole hospital."""
    doctors = hospital.doctors_map.values()
    if doctor_id is not None:
        doctors = [d for d in doctors if d["id"] == doctor_id]
    return {
        "patients": [_serialize_patient(p) for p in hospital.patients_list],
        "doctors": [_serialize_doctor(d) for d in doctors],
        # Step 18: beds come from bed_occupancy — only beds that
        # exist (removed beds are not listed) — with the ward each
        # bed belongs to.
        "beds": [
            {"bed": b["bed_no"],
             "patient_id": b["patient_id"],
             "status": "Free" if b["free"] else "Occupied",
             "ward": b["ward_name"]}
            for b in hospital.bed_occupancy()
        ],
        "pharmacy": _queue_items(hospital.pharmacy_q),
        "shifts": _shifts(),
        "on_duty": _shifts()[0] if hospital.shift_q.total else None,
        "undo_last": _undo_last(),
        "stats": _dashboard(),
    }


def _parse_int(value: Any) -> Optional[int]:
    """Parse an integer while rejecting booleans (since bool is a subclass of int)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _appt_list_params(query: Dict[str, List[str]]) -> Dict[str, Any]:
    """Filter/sort/page params shared by the Step 9 list and export
    routes — only the keys the caller actually sent."""
    params: Dict[str, Any] = {}
    for key in ("search", "date", "doctor_id", "department", "status",
                "sort", "order", "page", "per_page"):
        value = query.get(key, [None])[0]
        if value not in (None, ""):
            params[key] = value
    return params


def _filters_note(params: Dict[str, Any], total: int) -> str:
    """One line for the PDF subtitle: which filters were applied and
    how many appointments matched, plus today's date."""
    bits = [f"{key}={params[key]}" for key in
            ("search", "date", "doctor_id", "department", "status")
            if params.get(key)]
    note = "All appointments" if not bits else "Filters: " + ", ".join(bits)
    return (f"{note}  •  {total} appointment(s)  •  "
            f"{datetime.date.today().isoformat()}")


def _analytics_params(query: Dict[str, List[str]]) -> Dict[str, Any]:
    """period/date/doctor_id/department for the Step 12 analytics
    report — only the keys the caller actually sent."""
    params: Dict[str, Any] = {}
    period = query.get("period", [None])[0]
    if period not in (None, ""):
        params["period"] = period
    for key in ("date", "doctor_id", "department"):
        value = query.get(key, [None])[0]
        if value not in (None, ""):
            params[key] = value
    return params


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR allows two processes to bind the same port at once,
    # causing requests to hit a stale background server. Disable it on Windows.
    allow_reuse_address = os.name != "nt"


# ---------------------------------------------------------------- handler

class HospitalRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def end_headers(self) -> None:
        # Prevent caching of HTML pages and API routes so login transitions smoothly
        path = getattr(self, "path", "")
        if path in ("/", "/index.html", "/login.html") or path.endswith(".html") or path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        print(f"  [HTTP] {self.command} {self.path} -> "
              f"{args[1] if len(args) > 1 else ''}", flush=True)

    def _send_json(self, payload: Dict[str, Any], status: int = 200,
                   extra_headers: Optional[List[tuple]] = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra_headers or []):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, content_type: str,
                   filename: Optional[str] = None) -> None:
        """Plain-text response (used for the CSV export)."""
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str,
                    filename: Optional[str] = None) -> None:
        """Binary download response (used for the PDF export)."""
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def _forbidden(self, role: str) -> None:
        """403 answer when a logged-in role tries something it may not do."""
        self._send_json(
            {"ok": False, "error": f"Not allowed for your role ({role})."}, 403)

    def _doctor_filter(self) -> Optional[str]:
        """Doctor id to filter queues by, or None (Admin/Receptionist,
        or a Doctor with no linked doctor record)."""
        user = getattr(self, "_user", None) or {}
        if user.get("role") == "Doctor":
            return user.get("doctor_id")
        return None

    def _read_json_body(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return {}
        if length <= 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------ GET
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        if path.startswith("/api/"):
            # Step 19: the waiting-room TV screen cannot log in — the
            # display queue is the ONLY public endpoint. It is
            # read-only and returns only token + patient FIRST name
            # per doctor (no phone, no full name, no age, no bills).
            if path == "/api/display/queue":
                with state_lock:
                    return self._send_json({
                        "ok": True,
                        **hospital.display_queue_public()})
            # Every other API call needs a login — no session, no data.
            user = _session_user(self)
            if user is None:
                return self._send_json(
                    {"ok": False, "error": "Please log in first."}, 401)
            self._user = user
            return self._api_get(path, query)

        # Step 20: a QR card scan lands here — /patient/<id> sends
        # the browser to the dashboard with #patient-<id>, and the
        # dashboard opens that patient's record AFTER login (the
        # hash is read on load; login.html carries it through the
        # login). Public: the redirect itself leaks nothing (just a
        # patient ID), and the record still needs a login. A
        # non-numeric id is a 404.
        if path.startswith("/patient/"):
            raw = path.removeprefix("/patient/").strip("/")
            if not raw or "/" in raw or not raw.isdigit():
                return self._send_json(
                    {"ok": False, "error": "Patient ID must be a number."},
                    404)
            self.send_response(302)
            self.send_header("Location", f"/#patient-{int(raw)}")
            self.end_headers()
            return

        # Static pages: the dashboard itself needs a login — without
        # one, serve the login page instead. (CSS/JS/favicon stay
        # public so the login page can load.)
        if path == "/login.html":
            user = _session_user(self)
            if user is not None:
                token = _session_token(self)
                target = f"/index.html?token={token}" if token else "/index.html"
                self.send_response(303)
                self.send_header("Location", target)
                self.end_headers()
                return

        if path in ("/", "/index.html"):
            if _session_user(self) is None:
                self.path = "/login.html"
            else:
                self.path = "/index.html"
        return super().do_GET()

    def _api_get(self, path: str, query: Dict[str, List[str]]) -> None:
        """Authenticated GET /api/* routes (called only after login)."""
        with state_lock:
            if path == "/api/me":
                return self._send_json({"ok": True, "user": self._user})

            if path == "/api/state":
                return self._send_json(
                    {"ok": True,
                     "state": _state_payload(self._doctor_filter())})

            if path == "/api/dashboard":
                return self._send_json({"ok": True, "stats": _dashboard()})

            if path == "/api/patients":
                field = query.get("sort", ["id"])[0]
                field = "age" if field == "age" else "id"
                # Step 5: ?name= finds patients by part of their name
                # (case-insensitive) — an empty result is a plain empty
                # list, not an error. Step 8: the same search also
                # matches an exact patient ID and a phone number
                # ("0300" finds a patient whose phone is 0300-...).
                name = query.get("name", [None])[0]
                if name is not None:
                    matches = hospital.search_patients(name)
                    return self._send_json({
                        "ok": True, "name": name,
                        "patients": [_serialize_patient(
                            hospital.patients_map[p["id"]])
                            for p in matches],
                    })
                ordered = bubble_sort(hospital.patients_list, field)
                return self._send_json({
                    "ok": True, "sort": field,
                    "patients": [_serialize_patient(p) for p in ordered],
                })

            # ---- Step 13: discharge history for one patient.
            # Every role may read it (view).
            if path.startswith("/api/patients/") and path.endswith("/discharge"):
                raw = path.removeprefix("/api/patients/").removesuffix("/discharge").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                return self._send_json({
                    "ok": True, "patient_id": pid,
                    "discharge_status": hospital.patient_discharge_status(pid),
                    "history": hospital.discharge_history(pid),
                })

            # ---- Step 13: prescriptions for one patient. A Doctor
            # linked to one doctor only ever sees that doctor's
            # prescriptions, whatever they ask for.
            if path.startswith("/api/patients/") and path.endswith("/prescriptions"):
                raw = path.removeprefix("/api/patients/").removesuffix("/prescriptions").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                return self._send_json({
                    "ok": True, "patient_id": pid,
                    "prescriptions": hospital.list_prescriptions(
                        patient_id=pid, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 13: one prescription with its items and
            # dispensed state. A Doctor linked to one doctor may only
            # read their own doctor's prescriptions.
            if path.startswith("/api/prescriptions/"):
                raw = path.removeprefix("/api/prescriptions/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    rid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Prescription ID must be a number."}, 400)
                rx = hospital.get_prescription(rid)
                if rx is None:
                    return self._send_json(
                        {"ok": False, "error": "Prescription not found."}, 404)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None \
                        and doctor_filter != rx["doctor_id"]:
                    return self._forbidden(self._user["role"])
                return self._send_json({"ok": True, "prescription": rx})

            # ---- Step 14: the lab test catalogue (every role may
            # read it; only Admin changes it — see the POST/DELETE
            # routes below).
            if path == "/api/lab/tests":
                category = query.get("category", [None])[0]
                return self._send_json({
                    "ok": True,
                    "tests": hospital.list_lab_tests(category=category),
                })

            # ---- Step 14: lab orders for one patient. A Doctor
            # linked to one doctor only ever sees that doctor's
            # orders, whatever they ask for.
            if path.startswith("/api/patients/") and path.endswith("/lab-orders"):
                raw = path.removeprefix("/api/patients/").removesuffix("/lab-orders").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                status = query.get("status", [None])[0]
                return self._send_json({
                    "ok": True, "patient_id": pid,
                    "lab_orders": hospital.list_lab_orders(
                        patient_id=pid, status=status,
                        role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 14: all lab orders (the Laboratory view).
            # ?status=, ?q= (patient or test name), ?doctor_id=.
            # A Doctor linked to one doctor only ever sees that
            # doctor's orders, whatever they ask for.
            if path == "/api/lab-orders":
                return self._send_json({
                    "ok": True,
                    "lab_orders": hospital.list_lab_orders(
                        status=query.get("status", [None])[0],
                        doctor_id=query.get("doctor_id", [None])[0],
                        q=query.get("q", [None])[0],
                        role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 14: one lab order with its result and flag. A
            # Doctor linked to one doctor may only read their own
            # doctor's orders.
            if path.startswith("/api/lab-orders/"):
                raw = path.removeprefix("/api/lab-orders/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    oid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab order ID must be a number."}, 400)
                order = hospital.get_lab_order(oid)
                if order is None:
                    return self._send_json(
                        {"ok": False, "error": "Lab order not found."}, 404)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None \
                        and doctor_filter != order["doctor_id"]:
                    return self._forbidden(self._user["role"])
                return self._send_json({"ok": True, "lab_order": order})

            # ---- Step 15: OPD visits (the OPD view).
            # ?patient_id=, ?doctor_id=, ?status=, ?date=, ?q=
            # (patient name or reason). A Doctor linked to one doctor
            # only ever sees that doctor's visits, whatever they ask
            # for.
            if path == "/api/opd/visits":
                pid = None
                if query.get("patient_id"):
                    pid = _parse_int(query.get("patient_id")[0])
                    if pid is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Patient ID must be a number."}, 400)
                    if pid not in hospital.patients_map:
                        return self._send_json(
                            {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = query.get("doctor_id", [None])[0]
                if doctor_id is not None:
                    doctor_id = doctor_id.strip().upper()
                    if doctor_id not in hospital.doctors_map:
                        return self._send_json(
                            {"ok": False, "error": "Doctor not found."}, 404)
                status = query.get("status", [None])[0]
                if status not in (None, "") \
                        and status not in OPD_VISIT_STATUSES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Status must be one of: "
                         + ", ".join(OPD_VISIT_STATUSES) + "."}, 400)
                date = query.get("date", [None])[0]
                if date:
                    try:
                        date, _ = validate_appt_datetime(date, None)
                    except ValueError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "opd_visits": hospital.list_opd_visits(
                        patient_id=pid, doctor_id=doctor_id,
                        status=status or None, date=date,
                        q=query.get("q", [None])[0],
                        role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 15: one OPD visit. A Doctor linked to one
            # doctor may only read their own doctor's visits.
            if path.startswith("/api/opd/visits/"):
                raw = path.removeprefix("/api/opd/visits/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    vid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "OPD visit ID must be a number."}, 400)
                visit = hospital.get_opd_visit(vid)
                if visit is None:
                    return self._send_json(
                        {"ok": False, "error": "OPD visit not found."}, 404)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None \
                        and doctor_filter != visit["doctor_id"]:
                    return self._forbidden(self._user["role"])
                return self._send_json({"ok": True, "opd_visit": visit})

            # ---- Step 15: IPD admissions (the IPD view).
            # ?patient_id=, ?doctor_id=, ?status=, ?q= (patient name
            # or ward). A Doctor linked to one doctor only ever sees
            # that doctor's admissions, whatever they ask for.
            if path == "/api/ipd/admissions":
                pid = None
                if query.get("patient_id"):
                    pid = _parse_int(query.get("patient_id")[0])
                    if pid is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Patient ID must be a number."}, 400)
                    if pid not in hospital.patients_map:
                        return self._send_json(
                            {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = query.get("doctor_id", [None])[0]
                if doctor_id is not None:
                    doctor_id = doctor_id.strip().upper()
                    if doctor_id not in hospital.doctors_map:
                        return self._send_json(
                            {"ok": False, "error": "Doctor not found."}, 404)
                status = query.get("status", [None])[0]
                if status not in (None, "") \
                        and status not in IPD_ADMISSION_STATUSES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Status must be one of: "
                         + ", ".join(IPD_ADMISSION_STATUSES) + "."}, 400)
                return self._send_json({
                    "ok": True,
                    "ipd_admissions": hospital.list_ipd_admissions(
                        patient_id=pid, doctor_id=doctor_id,
                        status=status or None,
                        q=query.get("q", [None])[0],
                        role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 15: one IPD admission. A Doctor linked to one
            # doctor may only read their own doctor's admissions.
            if path.startswith("/api/ipd/admissions/"):
                raw = path.removeprefix("/api/ipd/admissions/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    aid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "IPD admission ID must be a number."},
                        400)
                adm = hospital.get_ipd_admission(aid)
                if adm is None:
                    return self._send_json(
                        {"ok": False, "error": "IPD admission not found."},
                        404)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None \
                        and doctor_filter != adm["doctor_id"]:
                    return self._forbidden(self._user["role"])
                return self._send_json({"ok": True, "ipd_admission": adm})

            # ---- Step 15: bed occupancy — every bed with who is in
            # it (patient, ward, admission) or Free, plus the totals.
            # Step 18: also grouped by ward, with per-ward totals.
            if path == "/api/ipd/beds":
                beds = hospital.bed_occupancy()
                return self._send_json({
                    "ok": True, "beds": beds,
                    "occupied": sum(1 for b in beds if not b["free"]),
                    "total": len(beds),
                    "wards": hospital.wards_with_occupancy(),
                })

            # ---- Step 16: staff list (the Staff Management view).
            # ?q= (name or notes), ?role=, ?shift=, ?status=,
            # ?department=. A bad filter value is a 400 with a plain
            # message; viewing is every role.
            if path == "/api/staff":
                staff_role = query.get("role", [None])[0]
                if staff_role not in (None, "") \
                        and staff_role not in STAFF_ROLES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Role must be one of: "
                         + ", ".join(STAFF_ROLES) + "."}, 400)
                shift = query.get("shift", [None])[0]
                if shift not in (None, "") \
                        and shift not in STAFF_SHIFTS:
                    return self._send_json(
                        {"ok": False,
                         "error": "Shift must be one of: "
                         + ", ".join(STAFF_SHIFTS) + "."}, 400)
                status = query.get("status", [None])[0]
                if status not in (None, "") \
                        and status not in STAFF_STATUSES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Status must be one of: "
                         + ", ".join(STAFF_STATUSES) + "."}, 400)
                return self._send_json({
                    "ok": True,
                    "staff": hospital.list_staff(
                        role=staff_role or None,
                        shift=shift or None,
                        status=status or None,
                        department=query.get("department", [None])[0],
                        q=query.get("q", [None])[0]),
                    "summary": hospital.staff_summary(),
                })

            # ---- Step 16: one staff member.
            if path.startswith("/api/staff/"):
                raw = path.removeprefix("/api/staff/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    sid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Staff ID must be a number."}, 400)
                member = hospital.get_staff(sid)
                if member is None:
                    return self._send_json(
                        {"ok": False, "error": "Staff member not found."},
                        404)
                return self._send_json({"ok": True, "staff": member})

            # ---- Step 18: wards with their beds and occupancy
            # figures (the Wards view). Viewing is every role.
            if path == "/api/wards":
                return self._send_json({
                    "ok": True,
                    "wards": hospital.list_wards(),
                    "total_beds": hospital.total_beds(),
                })

            # ---- Step 18: one ward with its beds and occupancy.
            if path.startswith("/api/wards/"):
                raw = path.removeprefix("/api/wards/").strip("/")
                parts = raw.split("/") if raw else []
                if len(parts) != 1:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    wid = int(parts[0])
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Ward ID must be a number."}, 400)
                ward = hospital.list_wards()
                found = [w for w in ward if w["id"] == wid]
                if not found:
                    return self._send_json(
                        {"ok": False, "error": "Ward not found."}, 404)
                return self._send_json({"ok": True, "ward": found[0]})

            # ---- Step 17: one patient's full history timeline
            # (newest first — appointments, OPD visits, IPD
            # admissions, lab orders, prescriptions, discharges,
            # bills, notes and clinical record entries, aggregated
            # from the real data). Viewing is every role; a Doctor
            # only ever sees their OWN patients' history (the
            # Hospital enforces it — a Doctor asking for another
            # doctor's patient gets 403).
            if path.startswith("/api/patients/") \
                    and path.endswith("/history"):
                raw = path.removeprefix("/api/patients/").removesuffix(
                    "/history").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                try:
                    items = hospital.patient_history(
                        pid, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"))
                    summary = hospital.history_summary(
                        pid, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                return self._send_json({
                    "ok": True,
                    "patient": _serialize_patient(
                        hospital.patients_map[pid]),
                    "history": items, "summary": summary,
                })

            # ---- Step 17: one patient's clinical record entries
            # (newest first). A Doctor only ever sees their own
            # doctor's entries (the list wrapper enforces it).
            if path.startswith("/api/patients/") \
                    and path.endswith("/medical-records"):
                raw = path.removeprefix(
                    "/api/patients/").removesuffix(
                        "/medical-records").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                return self._send_json({
                    "ok": True,
                    "medical_records": hospital.list_medical_records(
                        patient_id=pid, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 20: one patient's QR card (name, ID, age,
            # gender, blood group, emergency contact) + the QR
            # payload URL + the QR code as an SVG string. The
            # payload is built from the request's own Host header,
            # so the URL matches how the server was reached. Same
            # viewing rule as the patient record: Admin and
            # Receptionist any patient; a Doctor only their own
            # patients (the "own patient" rule from Medical Records).
            if path.startswith("/api/patients/") \
                    and path.endswith("/qr-card"):
                raw = path.removeprefix("/api/patients/").removesuffix(
                    "/qr-card").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                host = (self.headers.get("Host") or "").strip() \
                    or "127.0.0.1:8000"
                origin = f"http://{host}"
                try:
                    result = hospital.patient_qr_card(
                        pid, origin=origin, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                return self._send_json({
                    "ok": True, "patient_id": pid,
                    "card": result["card"],
                    "payload": result["payload"],
                    "qr_svg": result["qr_svg"],
                })

            if path.startswith("/api/patients/"):
                raw = path.removeprefix("/api/patients/").strip("/")
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                found = binary_search(
                    bubble_sort(hospital.patients_list, "id"), pid)
                if not found:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                # Step 13: the patient detail also carries the
                # discharge status + history, their prescriptions
                # and the unpaid-bills warning. Step 14: it also
                # carries their lab orders. Step 15: it also carries
                # their OPD visits and IPD admissions, latest first.
                # Step 17: it also carries their clinical record
                # entries and a compact history summary (counts per
                # kind) — a Doctor asking for a patient who is not
                # theirs gets an empty summary here (the history
                # endpoint itself refuses with 403), so the card
                # never breaks for a doctor looking at another
                # doctor's patient.
                status = hospital.patient_discharge_status(pid)
                try:
                    history_summary = hospital.history_summary(
                        pid, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError:
                    history_summary = {
                        kind: 0 for kind in hospital.HISTORY_KINDS}
                    history_summary["total"] = 0
                return self._send_json(
                    {"ok": True, "patient": _serialize_patient(found),
                     "discharge_status": status,
                     "discharge_history": hospital.discharge_history(pid),
                     "prescriptions": hospital.list_prescriptions(
                         patient_id=pid, role=self._user["role"],
                         user_doctor_id=self._user.get("doctor_id")),
                     "lab_orders": hospital.list_lab_orders(
                         patient_id=pid, role=self._user["role"],
                         user_doctor_id=self._user.get("doctor_id")),
                     "opd_visits": hospital.list_opd_visits(
                         patient_id=pid, role=self._user["role"],
                         user_doctor_id=self._user.get("doctor_id")),
                     "ipd_admissions": hospital.list_ipd_admissions(
                         patient_id=pid, role=self._user["role"],
                         user_doctor_id=self._user.get("doctor_id")),
                     "medical_records": hospital.list_medical_records(
                         patient_id=pid, role=self._user["role"],
                         user_doctor_id=self._user.get("doctor_id")),
                     "history_summary": history_summary,
                     "unpaid_bills": status["unpaid_bills"],
                     "unpaid_total": status["unpaid_total"]})

            if path == "/api/doctors":
                docs = hospital.doctors_map.values()
                doctor_id = self._doctor_filter()
                if doctor_id is not None:
                    docs = [d for d in docs if d["id"] == doctor_id]
                return self._send_json({
                    "ok": True,
                    "doctors": [_serialize_doctor(d) for d in docs],
                })

            # ---- Step 4: appointments scheduled for a date (today by
            # default). A Doctor user linked to one doctor only ever
            # sees that doctor's appointments, whatever they ask for.
            if path == "/api/appointments":
                date = query.get("date", [None])[0] or \
                    datetime.date.today().isoformat()
                try:
                    date, _ = validate_appt_datetime(date, None)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                doctor_id = self._doctor_filter()
                if doctor_id is None:
                    doctor_id = query.get("doctor_id", [None])[0]
                if doctor_id is not None:
                    doctor_id = doctor_id.strip().upper()
                    if doctor_id not in hospital.doctors_map:
                        return self._send_json(
                            {"ok": False, "error": "Doctor not found."}, 404)
                return self._send_json({
                    "ok": True, "date": date,
                    "appointments": hospital.appointments_for_date(
                        date, doctor_id),
                })

            # ---- Step 8: booked times for one doctor on one day —
            # the availability the booking form shows, so taken slots
            # are visible before a time is picked. A Doctor user
            # linked to one doctor only ever sees their own day.
            # Step 11: the reply also carries the doctor's working
            # pattern ("availability", None when not set yet) and the
            # day's bookable "slots" (each marked available or
            # booked), plus an "unavailable_reason" when there are no
            # slots (holiday, leave, not a working day).
            if path == "/api/appointments/slots":
                doctor_id = query.get("doctor_id", [None])[0]
                date = query.get("date", [None])[0] or \
                    datetime.date.today().isoformat()
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    doctor_id = doctor_filter
                if not doctor_id:
                    return self._send_json(
                        {"ok": False,
                         "error": "doctor_id is required."}, 400)
                doctor_id = doctor_id.strip().upper()
                if doctor_id not in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor not found."}, 404)
                try:
                    slots = hospital.availability_slots(doctor_id, date)
                    date, _ = validate_appt_datetime(date, None)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "doctor_id": doctor_id, "date": date,
                    "booked": slots["booked"],
                    "availability": slots["availability"],
                    "slots": slots["slots"],
                    "unavailable_reason": slots["unavailable_reason"],
                })

            # ---- Step 11: a doctor's availability + leave. A Doctor
            # user linked to one doctor only ever sees their own.
            if path == "/api/availability":
                doctor_id = self._doctor_filter()
                if doctor_id is None:
                    doctor_id = query.get("doctor_id", [None])[0]
                if not doctor_id:
                    return self._send_json(
                        {"ok": False,
                         "error": "doctor_id is required."}, 400)
                doctor_id = doctor_id.strip().upper()
                try:
                    avail = hospital.get_doctor_availability(doctor_id)
                    leaves = hospital.list_doctor_leaves(
                        doctor_id, role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"))
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "doctor_id": doctor_id,
                    "availability": avail, "leaves": leaves,
                })

            # ---- Step 11: hospital holidays (every role may view).
            if path == "/api/holidays":
                return self._send_json({
                    "ok": True, "holidays": hospital.list_holidays(),
                })

            # ---- Step 10: the appointment calendar — every
            # appointment in a date range (both ends inclusive).
            # Defaults: this month. A Doctor user linked to one
            # doctor only ever sees that doctor's appointments,
            # whatever they ask for.
            if path == "/api/appointments/calendar":
                start = query.get("from", [None])[0]
                end = query.get("to", [None])[0]
                if start in (None, ""):
                    start = datetime.date.today().replace(day=1).isoformat()
                if end in (None, ""):
                    today = datetime.date.today()
                    if today.month == 12:
                        next_first = datetime.date(today.year + 1, 1, 1)
                    else:
                        next_first = datetime.date(
                            today.year, today.month + 1, 1)
                    end = (next_first
                           - datetime.timedelta(days=1)).isoformat()
                doctor_id = self._doctor_filter()
                if doctor_id is None:
                    doctor_id = query.get("doctor_id", [None])[0]
                department = query.get("department", [None])[0]
                try:
                    start, _ = validate_appt_datetime(start, None)
                    end, _ = validate_appt_datetime(end, None)
                    rows = hospital.calendar_appointments(
                        start, end, doctor_id=doctor_id,
                        department=department)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "from": start, "to": end,
                    "appointments": rows,
                })

            # ---- Step 9: the appointments table — server-side
            # search, filters, sorting and pagination. A Doctor user
            # linked to one doctor only ever sees that doctor's
            # appointments, whatever they ask for.
            if path == "/api/appointments/list":
                params = _appt_list_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                try:
                    result = hospital.list_appointments(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({"ok": True, **result})

            # ---- Step 9: the same filtered table as a download —
            # CSV (opens in Excel) or PDF (pure-Python generator).
            # No pagination here: every matching row is exported.
            if path == "/api/appointments/export.csv":
                params = _appt_list_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                params.pop("page", None)
                params.pop("per_page", None)
                try:
                    rows = hospital.filter_appointments(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_text(
                    hospital.appointments_to_csv(rows),
                    "text/csv; charset=utf-8", "appointments.csv")

            if path == "/api/appointments/export.pdf":
                params = _appt_list_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                params.pop("page", None)
                params.pop("per_page", None)
                try:
                    rows = hospital.filter_appointments(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_bytes(
                    appointments_pdf(
                        rows, "Appointments — City Care Hospital",
                        _filters_note(params, len(rows))),
                    "application/pdf", "appointments.pdf")

            # ---- Step 9: one appointment's full details — patient,
            # doctor, payment status and status history. A Doctor
            # linked to one doctor may only open their own queue's.
            if path.startswith("/api/appointments/by-id/"):
                raw = path.removeprefix("/api/appointments/by-id/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                apt_id = urllib.parse.unquote(raw)
                detail = hospital.appointment_detail(apt_id)
                if detail is None:
                    return self._send_json(
                        {"ok": False, "error": "Appointment not found."}, 404)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None \
                        and doctor_filter != detail["appointment"]["doctor_id"]:
                    return self._forbidden(self._user["role"])
                return self._send_json({"ok": True, **detail})

            # ---- Step 6: status history for one appointment
            # (doctor + token). Every role may read it; a Doctor
            # linked to one doctor may only read their own queue's.
            if path.startswith("/api/appointments/") and path.endswith("/history"):
                parts = path.removeprefix("/api/appointments/").removesuffix("/history").strip("/").split("/")
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                doc_id = parts[0].strip().upper()
                token = parts[1].strip().upper()
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None and doctor_filter != doc_id:
                    return self._forbidden(self._user["role"])
                if doc_id not in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor not found."}, 404)
                appt = hospital.get_appointment(doc_id, token)
                if appt is None:
                    return self._send_json(
                        {"ok": False, "error": "Appointment not found."}, 404)
                return self._send_json({
                    "ok": True, "appointment": appt,
                    "history": hospital.appointment_history(doc_id, token),
                })

            if path == "/api/beds":
                return self._send_json(
                    {"ok": True, "beds": _state_payload()["beds"]})

            if path == "/api/pharmacy":
                return self._send_json(
                    {"ok": True, "queue": _queue_items(hospital.pharmacy_q)})

            if path == "/api/shifts":
                shifts = _shifts()
                return self._send_json({
                    "ok": True, "shifts": shifts,
                    "on_duty": shifts[0] if shifts else None,
                })

            if path == "/api/users":
                if not can(self._user["role"], "manage_users"):
                    return self._forbidden(self._user["role"])
                return self._send_json(
                    {"ok": True, "users": auth_store.list_users()})

            # ---- Step 3: Billing + Reports (read-only for every role)
            if path == "/api/bills":
                pid = None
                if query.get("patient_id"):
                    pid = _parse_int(query.get("patient_id")[0])
                    if pid is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Patient ID must be a number."}, 400)
                status = query.get("status", [None])[0]
                if status not in (None, "Paid", "Unpaid"):
                    return self._send_json(
                        {"ok": False,
                         "error": "Status must be Paid or Unpaid."}, 400)
                return self._send_json({
                    "ok": True,
                    "bills": hospital.billing.list_bills(
                        patient_id=pid, status=status),
                })

            if path == "/api/bills/export":
                # CSV download — a plain link, the browser sends the
                # session cookie with it, so it stays behind the login.
                return self._send_text(
                    hospital.billing.to_csv(),
                    "text/csv; charset=utf-8", "bills.csv")

            if path.startswith("/api/bills/"):
                raw = path.removeprefix("/api/bills/").strip("/")
                try:
                    bill_id = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Bill ID must be a number."}, 400)
                bill = hospital.billing.get_bill(bill_id)
                if bill is None:
                    return self._send_json(
                        {"ok": False, "error": "Bill not found."}, 404)
                return self._send_json({"ok": True, "bill": bill})

            if path == "/api/reports":
                date = query.get("date", [None])[0] or \
                    datetime.date.today().isoformat()
                try:
                    datetime.date.fromisoformat(date)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Date must look like 2026-11-27."}, 400)
                return self._send_json(
                    {"ok": True, "report": hospital.daily_report(date)})

            # ---- Step 12: in-app notifications — newest first, with
            # the unread count for the bell badge. Tomorrow's
            # reminders are generated first, so the list never misses
            # one. A Doctor user linked to one doctor only ever sees
            # their own queue's notifications plus hospital-wide ones.
            if path == "/api/notifications":
                if not can(self._user["role"], "view_notifications"):
                    return self._forbidden(self._user["role"])
                hospital.refresh_reminders()
                ntype = query.get("type", [None])[0]
                if ntype not in (None, "") \
                        and ntype not in NOTIFICATION_TYPES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Type must be one of: "
                         + ", ".join(NOTIFICATION_TYPES) + "."}, 400)
                unread_only = query.get(
                    "unread_only", ["0"])[0] in ("1", "true", "yes")
                limit = _parse_int(query.get("limit", [None])[0]) or 100
                try:
                    rows = hospital.list_notifications(
                        role=self._user["role"],
                        user_doctor_id=self._user.get("doctor_id"),
                        ntype=ntype or None, unread_only=unread_only,
                        limit=limit)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "notifications": rows,
                    "unread_count":
                        hospital.unread_notifications_count(
                            role=self._user["role"],
                            user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 12: the analytics report — daily / weekly /
            # monthly, with doctor and department filters. A Doctor
            # user linked to one doctor only ever sees their own
            # queue's figures, whatever they ask for.
            if path == "/api/reports/analytics":
                params = _analytics_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                try:
                    report = hospital.appointment_report(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({"ok": True, "report": report})

            # ---- Step 12: the same report as a download — CSV
            # (opens in Excel) or PDF (pure-Python generator). Same
            # filters and the same Doctor scoping as the JSON report.
            if path == "/api/reports/analytics.csv":
                params = _analytics_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                try:
                    report = hospital.appointment_report(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_text(
                    hospital.report_to_csv(report),
                    "text/csv; charset=utf-8",
                    f"report-{report['period']}-{report['from']}.csv")

            if path == "/api/reports/analytics.pdf":
                params = _analytics_params(query)
                doctor_filter = self._doctor_filter()
                if doctor_filter is not None:
                    params["doctor_id"] = doctor_filter
                try:
                    report = hospital.appointment_report(**params)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_bytes(
                    report_pdf(report), "application/pdf",
                    f"report-{report['period']}-{report['from']}.pdf")

            # Unknown API route: answer JSON, never an HTML 404 page —
            # the frontend's res.json() would throw on HTML and the
            # whole page would die silently with no error message.
            return self._send_json(
                {"ok": False, "error": "Unknown endpoint."}, 404)

    # ----------------------------------------------------------- POST
    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # Support native HTML form POST to /login or /api/login
        ctype = self.headers.get("Content-Type", "")
        if path in ("/login", "/api/login") and "application/x-www-form-urlencoded" in ctype:
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                length = 0
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
            params = urllib.parse.parse_qs(raw)
            username = params.get("username", [""])[0].strip()
            password = params.get("password", [""])[0].strip()
            user = auth_store.authenticate(username, password)
            if user is None:
                self.send_response(303)
                self.send_header("Location", "/login.html?error=Wrong%20username%20or%20password")
                self.end_headers()
                return
            token = _new_session(user)
            cookie = (f"{SESSION_COOKIE}={token}; Path=/;"
                      f" SameSite=Lax; Max-Age={SESSION_MAX_AGE}")
            self.send_response(303)
            self.send_header("Set-Cookie", cookie)
            self.send_header("Location", f"/index.html?token={token}")
            self.end_headers()
            return

        data = self._read_json_body()

        # ---- Login / logout need no session (they make or break one).
        if path in ("/login", "/api/login"):
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", ""))
            user = auth_store.authenticate(username, password)
            if user is None:
                return self._send_json(
                    {"ok": False, "error": "Wrong username or password."}, 401)
            token = _new_session(user)
            cookie = (f"{SESSION_COOKIE}={token}; HttpOnly; Path=/;"
                      f" SameSite=Lax; Max-Age={SESSION_MAX_AGE}")
            return self._send_json(
                {"ok": True, "message": f"Logged in as {user['username']}.",
                 "user": user, "token": token},
                extra_headers=[("Set-Cookie", cookie)])

        if path == "/api/logout":
            _drop_session(_session_token(self))
            return self._send_json(
                {"ok": True, "message": "Logged out."},
                extra_headers=[("Set-Cookie",
                                f"{SESSION_COOKIE}=; HttpOnly; Path=/;"
                                " SameSite=Lax; Max-Age=0")])

        # ---- Everything else needs a login.
        if not path.startswith("/api/"):
            return self._send_json(
                {"ok": False, "error": "Unknown endpoint."}, 404)
        user = _session_user(self)
        if user is None:
            return self._send_json(
                {"ok": False, "error": "Please log in first."}, 401)
        self._user = user
        return self._api_post(path, data)

    def _api_post(self, path: str, data: Dict[str, Any]) -> None:
        """Authenticated POST /api/* routes (called only after login)."""
        role = self._user["role"]

        with state_lock:
            # ---- Change my own password (every role)
            if path == "/api/change-password":
                current = str(data.get("current_password", ""))
                new = str(data.get("new_password", ""))
                again = str(data.get("new_password_again", new))
                if new != again:
                    return self._send_json(
                        {"ok": False,
                         "error": "New passwords do not match."}, 400)
                try:
                    ok = auth_store.change_password(
                        self._user["username"], current, new)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                if not ok:
                    return self._send_json(
                        {"ok": False, "error": "Wrong current password."}, 400)
                return self._send_json(
                    {"ok": True, "message": "Password changed."})

            # ---- Users (Admin only)
            if path == "/api/users":
                if not can(role, "manage_users"):
                    return self._forbidden(role)
                username = str(data.get("username", "")).strip()
                password = str(data.get("password", ""))
                new_role = str(data.get("role", "")).strip().title()
                doctor_id = str(data.get("doctor_id", "")).strip()
                try:
                    created = auth_store.create_user(
                        username, password, new_role, doctor_id)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json(
                    {"ok": True, "message": f"User {username} created.",
                     "user": created})

            if path.startswith("/api/users/") and path.endswith("/reset"):
                if not can(role, "manage_users"):
                    return self._forbidden(role)
                username = path.removeprefix("/api/users/").removesuffix("/reset").strip("/")
                new_password = str(data.get("new_password", ""))
                try:
                    auth_store.reset_password(username, new_password)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json(
                    {"ok": True,
                     "message": f"Password reset for {username}."})

            # ---- Add Patient
            if path == "/api/patients":
                if not can(role, "add_patient"):
                    return self._forbidden(role)
                pid = _parse_int(data.get("id"))
                age = _parse_int(data.get("age"))
                if pid is None or age is None:
                    return self._send_json(
                        {"ok": False, "error": "ID and Age must be numbers."}, 400)
                if pid <= 0:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a positive number."}, 400)
                if not (0 <= age <= 150):
                    return self._send_json(
                        {"ok": False, "error": "Age must be between 0 and 150."}, 400)
                name = str(data.get("name", "")).strip()
                problem = str(data.get("problem", "")).strip()
                if not name or not problem:
                    return self._send_json(
                        {"ok": False, "error": "Name and Problem are required."}, 400)
                # Step 8: Father Name, Phone and Gender are optional —
                # a bad phone or gender is a 400 with a plain message.
                # Step 20: Blood Group and an emergency contact name +
                # phone are optional the same way (a bad blood group
                # is a 400; the emergency phone is free text).
                father_name = str(data.get("father_name", "") or "").strip()
                emergency_contact_name = str(
                    data.get("emergency_contact_name", "") or "").strip()
                emergency_contact_phone = str(
                    data.get("emergency_contact_phone", "") or "").strip()
                try:
                    phone = validate_phone(data.get("phone", ""))
                    gender = validate_gender(data.get("gender", ""))
                    blood_group = validate_blood_group(
                        data.get("blood_group", ""))
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                if pid in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "ID already exists."}, 400)
                hospital.add_patient(pid, name, age, problem,
                                     father_name=father_name, phone=phone,
                                     gender=gender,
                                     blood_group=blood_group,
                                     emergency_contact_name=emergency_contact_name,
                                     emergency_contact_phone=emergency_contact_phone)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Could not add patient."}, 400)
                return self._send_json({
                    "ok": True, "message": "Patient added.",
                    "patient": _serialize_patient(hospital.patients_map[pid]),
                })

            # ---- Add Note
            if path.startswith("/api/patients/") and path.endswith("/notes"):
                if not can(role, "add_note"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").removesuffix("/notes").strip("/")
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                patient = hospital.patients_map.get(pid)
                if not patient:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                note = str(data.get("note", "")).strip()
                if not note:
                    return self._send_json(
                        {"ok": False, "error": "Note text is required."}, 400)
                before = len(_notes_of(patient))
                hospital.add_note(pid, note)
                if len(_notes_of(patient)) != before + 1:
                    return self._send_json(
                        {"ok": False, "error": "Could not add note."}, 400)
                return self._send_json({
                    "ok": True, "message": "Note added.",
                    "patient": _serialize_patient(patient),
                })

            # ---- Step 13: Discharge a patient. Frees their bed at
            # once and records who/when/why. Admin discharges anyone;
            # a Doctor only their own patients (the fine rule lives
            # in Hospital.discharge_patient); a Receptionist gets
            # 403. Unpaid bills come back as a WARNING, never a block.
            if path.startswith("/api/patients/") and path.endswith("/discharge"):
                if not can(role, "discharge_patient"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").removesuffix("/discharge").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                try:
                    result = hospital.discharge_patient(
                        pid, reason=data.get("reason", ""),
                        notes=data.get("notes", ""),
                        discharged_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                rec = result["discharge"]
                msg = (f"Discharged {rec['patient_name']} (#{pid})"
                       + (f" — bed {result['bed_freed']} freed."
                          if result["bed_freed"] is not None
                          else " — no bed occupied."))
                if result["unpaid_total"]:
                    msg += (f" Warning: Rs {result['unpaid_total']} still"
                            f" owed ({result['unpaid_bills']} unpaid bill(s)).")
                return self._send_json({
                    "ok": True, "message": msg, **result,
                    "patient": _serialize_patient(
                        hospital.patients_map[pid]),
                })

            # ---- Step 13: Write a prescription for a patient.
            # Body: {doctor_id, apt_id?, items: [{medicine, dose,
            # timing, duration, notes?}]}. Admin any doctor; a Doctor
            # only their own patients under their own doctor (the
            # fine rule lives in Hospital.create_prescription); a
            # Receptionist gets 403.
            if path.startswith("/api/patients/") and path.endswith("/prescriptions"):
                if not can(role, "write_prescription"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").removesuffix("/prescriptions").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = str(data.get("doctor_id", "")).strip().upper()
                if not doctor_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."}, 400)
                items = data.get("items")
                if not isinstance(items, list) or not items:
                    return self._send_json(
                        {"ok": False,
                         "error": "At least one medicine is required."}, 400)
                try:
                    rx = hospital.create_prescription(
                        pid, doctor_id, items,
                        apt_id=data.get("apt_id"),
                        prescribed_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Prescription #{rx['id']} written for "
                               f"{rx['patient_name']} by {rx['doctor_name']}.",
                    "prescription": rx,
                })

            # ---- Step 14: add a lab test to the catalogue (Admin
            # only). Body: {name, category?, price?, normal_range?,
            # notes?}.
            if path == "/api/lab/tests":
                if not can(role, "manage_lab_tests"):
                    return self._forbidden(role)
                name = str(data.get("name", "")).strip()
                if not name:
                    return self._send_json(
                        {"ok": False, "error": "Test name is required."}, 400)
                price = _parse_int(data.get("price", 0))
                if price is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Price must be a whole number of rupees."},
                        400)
                try:
                    test = hospital.add_lab_test(
                        name, data.get("category", "Other"), price,
                        data.get("normal_range", ""), data.get("notes", ""),
                        role=role)
                except (ValueError, PermissionError) as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Lab test #{test['id']} added: "
                               f"{test['name']} — Rs {test['price']}.",
                    "test": test,
                })

            # ---- Step 14: edit a catalogue test (Admin only). Only
            # the fields you send change; orders already made keep
            # the price and range they were ordered with.
            if path.startswith("/api/lab/tests/"):
                if not can(role, "manage_lab_tests"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/lab/tests/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    tid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab test ID must be a number."}, 400)
                price = data.get("price")
                if price is not None:
                    price = _parse_int(price)
                    if price is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Price must be a whole number of rupees."},
                            400)
                try:
                    test = hospital.edit_lab_test(
                        tid, data.get("name"), data.get("category"), price,
                        data.get("normal_range"), data.get("notes"),
                        role=role)
                except (ValueError, PermissionError) as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Lab test #{tid} updated.",
                    "test": test,
                })

            # ---- Step 14: order lab tests for a patient. Body:
            # {test_ids: [1, 3], doctor_id, apt_id?} — one order per
            # test. Admin any patient; a Doctor only their own
            # patients under their own doctor (the fine rule lives in
            # Hospital.order_lab_tests); a Receptionist gets 403.
            if path.startswith("/api/patients/") and path.endswith("/lab-orders"):
                if not can(role, "order_lab_test"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").removesuffix("/lab-orders").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = str(data.get("doctor_id", "")).strip().upper()
                if not doctor_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."}, 400)
                test_ids = data.get("test_ids")
                if not isinstance(test_ids, list) or not test_ids:
                    return self._send_json(
                        {"ok": False,
                         "error": "At least one lab test is required."}, 400)
                try:
                    test_ids = [int(t) for t in test_ids]
                except (TypeError, ValueError):
                    return self._send_json(
                        {"ok": False,
                         "error": "Test IDs must be numbers."}, 400)
                try:
                    orders = hospital.order_lab_tests(
                        pid, test_ids, doctor_id,
                        apt_id=data.get("apt_id"),
                        ordered_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                total = sum(o["price"] for o in orders)
                return self._send_json({
                    "ok": True,
                    "message": f"{len(orders)} lab test(s) ordered for "
                               f"{orders[0]['patient_name']} — "
                               f"Rs {total} total.",
                    "lab_orders": orders,
                })

            # ---- Step 14: collect a sample (Ordered -> Sample
            # Collected). Admin + Receptionist (the lab desk) only;
            # a Doctor gets 403.
            if path.startswith("/api/lab-orders/") and path.endswith("/collect"):
                if not can(role, "collect_lab_sample"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/lab-orders/").removesuffix("/collect").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    oid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab order ID must be a number."}, 400)
                try:
                    order = hospital.collect_lab_order(
                        oid, collected_by=self._user["username"], role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Sample collected for lab order #{oid} "
                               f"({order['test_name']}).",
                    "lab_order": order,
                })

            # ---- Step 14: enter a result (Sample Collected ->
            # Completed). Body: {value, unit?, remarks?}. Admin or
            # the ORDERING Doctor only (the fine rule lives in
            # Hospital.enter_lab_result); a Receptionist gets 403.
            # A numeric result is auto-flagged Normal / High / Low.
            if path.startswith("/api/lab-orders/") and path.endswith("/result"):
                if not can(role, "enter_lab_result"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/lab-orders/").removesuffix("/result").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    oid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab order ID must be a number."}, 400)
                value = str(data.get("value", "")).strip()
                if not value:
                    return self._send_json(
                        {"ok": False, "error": "Result value is required."}, 400)
                try:
                    order = hospital.enter_lab_result(
                        oid, value, data.get("unit", ""),
                        data.get("remarks", ""),
                        result_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                flag = f" [{order['flag']}]" if order.get("flag") else ""
                return self._send_json({
                    "ok": True,
                    "message": f"Result saved for lab order #{oid}: "
                               f"{order['result_value']}"
                               + (f" {order['result_unit']}"
                                  if order.get("result_unit") else "")
                               + flag + ".",
                    "lab_order": order,
                })

            # ---- Step 14: cancel a lab order (Ordered or Sample
            # Collected -> Cancelled). Admin or the ordering Doctor
            # only; a Completed order can never be cancelled.
            if path.startswith("/api/lab-orders/") and path.endswith("/cancel"):
                if not can(role, "cancel_lab_order"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/lab-orders/").removesuffix("/cancel").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    oid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab order ID must be a number."}, 400)
                try:
                    order = hospital.cancel_lab_order(
                        oid, cancelled_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Lab order #{oid} cancelled "
                               f"({order['test_name']}).",
                    "lab_order": order,
                })

            # ---- Step 15: register an OPD visit (walk-in — no
            # appointment needed). Body: {patient_id, doctor_id,
            # reason, apt_id?, date?, time?}. Admin + Receptionist
            # for anyone; a Doctor only for their own patients under
            # their own doctor (the fine rule lives in
            # Hospital.register_opd_visit).
            if path == "/api/opd/visits":
                if not can(role, "register_opd_visit"):
                    return self._forbidden(role)
                pid = _parse_int(data.get("patient_id"))
                if pid is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = str(data.get("doctor_id", "")).strip().upper()
                if not doctor_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."}, 400)
                if doctor_id not in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor not found."}, 404)
                reason = str(data.get("reason", "")).strip()
                if not reason:
                    return self._send_json(
                        {"ok": False, "error": "Reason is required."}, 400)
                try:
                    visit = hospital.register_opd_visit(
                        pid, doctor_id, reason,
                        apt_id=data.get("apt_id"),
                        appt_date=data.get("date"),
                        appt_time=data.get("time"),
                        created_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"OPD visit #{visit['id']} registered for "
                               f"{visit['patient_name']} with "
                               f"{visit['doctor_name']} — "
                               f"Rs {visit['fee']} (Waiting).",
                    "opd_visit": visit,
                })

            # ---- Step 15: start / complete / cancel / bill an OPD
            # visit. Starting and completing is Admin + the visit's
            # own Doctor (a Receptionist gets 403); cancelling is
            # Admin + Receptionist + the visit's own Doctor; billing
            # is Admin + Receptionist, and only a Completed visit
            # can be billed.
            if path.startswith("/api/opd/visits/"):
                raw = path.removeprefix("/api/opd/visits/").strip("/")
                parts = [p for p in raw.split("/") if p]
                if len(parts) != 2 or parts[1] not in (
                        "start", "complete", "cancel", "bill"):
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                action = parts[1]
                perm = {"start": "start_opd_visit",
                        "complete": "complete_opd_visit",
                        "cancel": "cancel_opd_visit",
                        "bill": "bill_opd_visit"}[action]
                if not can(role, perm):
                    return self._forbidden(role)
                try:
                    vid = int(parts[0])
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "OPD visit ID must be a number."}, 400)
                if hospital.get_opd_visit(vid) is None:
                    return self._send_json(
                        {"ok": False, "error": "OPD visit not found."}, 404)
                try:
                    if action == "start":
                        visit = hospital.start_opd_visit(
                            vid, started_by=self._user["username"],
                            role=role,
                            user_doctor_id=self._user.get("doctor_id"))
                        message = (f"OPD visit #{vid} is now "
                                   "In Consultation.")
                    elif action == "complete":
                        visit = hospital.complete_opd_visit(
                            vid, completed_by=self._user["username"],
                            role=role,
                            user_doctor_id=self._user.get("doctor_id"))
                        message = f"OPD visit #{vid} is now Completed."
                    elif action == "cancel":
                        visit = hospital.cancel_opd_visit(
                            vid, cancelled_by=self._user["username"],
                            role=role,
                            user_doctor_id=self._user.get("doctor_id"))
                        message = f"OPD visit #{vid} cancelled."
                    else:
                        bill = hospital.generate_opd_bill(vid, role=role)
                        return self._send_json({
                            "ok": True,
                            "message": f"Bill #{bill['id']} created — "
                                       f"Total Rs {bill['total']} (Unpaid).",
                            "bill": bill,
                            "opd_visit": hospital.get_opd_visit(vid),
                        })
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json(
                    {"ok": True, "message": message, "opd_visit": visit})

            # ---- Step 15: admit a patient (IPD). Body: {patient_id,
            # doctor_id, bed_no, ward?, reason?} — Step 18 adds
            # ward_id?: when given, the bed must belong to that ward
            # and the admission's ward label becomes the ward's name.
            # Admin + Receptionist only (bed management); a Doctor
            # gets 403. The bed must be free and the patient not
            # already admitted (Hospital.admit_patient refuses both
            # with a plain message). Discharging an admitted patient
            # goes through the Step 13 discharge flow (POST
            # /api/patients/<id>/discharge), which closes the
            # admission and frees the bed.
            if path == "/api/ipd/admissions":
                if not can(role, "admit_patient"):
                    return self._forbidden(role)
                pid = _parse_int(data.get("patient_id"))
                if pid is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = str(data.get("doctor_id", "")).strip().upper()
                if not doctor_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."}, 400)
                if doctor_id not in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor not found."}, 404)
                bed_no = _parse_int(data.get("bed_no"))
                if bed_no is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Bed number must be a whole number."}, 400)
                # Step 18: ward-first — when a ward_id is given the
                # bed must belong to that ward (Hospital enforces
                # it); without one the old ward label is kept.
                ward_id = _parse_int(data.get("ward_id"))
                if data.get("ward_id") not in (None, "") \
                        and ward_id is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Ward ID must be a number."}, 400)
                if ward_id is not None \
                        and hospital.get_ward(ward_id) is None:
                    return self._send_json(
                        {"ok": False, "error": "Ward not found."}, 404)
                try:
                    adm = hospital.admit_patient(
                        pid, doctor_id, bed_no,
                        ward=data.get("ward", "General") or "General",
                        reason=data.get("reason", ""),
                        admitted_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"),
                        ward_id=ward_id)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Admission #{adm['id']}: "
                               f"{adm['patient_name']} is now in Bed "
                               f"{adm['bed_no']} ({adm['ward']}) under "
                               f"{adm['doctor_name']}.",
                    "ipd_admission": adm,
                })

            # ---- Step 16: add a staff member. Body: {name, role,
            # phone?, shift?, department?, joining_date?, salary?,
            # notes?}. Admin only (a Doctor or Receptionist gets
            # 403); the store validates the name, role, shift, date
            # and salary.
            if path == "/api/staff":
                if not can(role, "manage_staff"):
                    return self._forbidden(role)
                name = str(data.get("name", "")).strip()
                if not name:
                    return self._send_json(
                        {"ok": False,
                         "error": "Staff name is required."}, 400)
                staff_role = str(data.get("role", "")).strip()
                if staff_role not in STAFF_ROLES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Role must be one of: "
                         + ", ".join(STAFF_ROLES) + "."}, 400)
                shift = str(data.get("shift", "")).strip() or "Morning"
                if shift not in STAFF_SHIFTS:
                    return self._send_json(
                        {"ok": False,
                         "error": "Shift must be one of: "
                         + ", ".join(STAFF_SHIFTS) + "."}, 400)
                salary = 0
                if data.get("salary") not in (None, ""):
                    raw_salary = data.get("salary")
                    if isinstance(raw_salary, float) \
                            and not raw_salary.is_integer():
                        return self._send_json(
                            {"ok": False,
                             "error": "Salary must be a whole number of"
                             " rupees."}, 400)
                    salary = _parse_int(raw_salary)
                    if salary is None or salary < 0:
                        return self._send_json(
                            {"ok": False,
                             "error": "Salary must be a whole number of"
                             " rupees (0 or more)."}, 400)
                try:
                    member = hospital.add_staff(
                        name, staff_role,
                        phone=str(data.get("phone", "")).strip(),
                        shift=shift,
                        department=str(
                            data.get("department", "")).strip(),
                        joining_date=data.get("joining_date") or None,
                        salary=salary,
                        notes=str(data.get("notes", "")).strip(),
                        created_by=self._user["username"],
                        user_role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Staff #{member['id']} added — "
                               f"{member['name']} ({member['role']}, "
                               f"{member['shift']}).",
                    "staff": member,
                })

            # ---- Step 16: edit a staff member. Body: any of {name,
            # role, phone, shift, department, joining_date, salary,
            # status, notes} — only the given fields change, the ID
            # never changes. Admin only.
            if path.startswith("/api/staff/"):
                if not can(role, "manage_staff"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/staff/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    sid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Staff ID must be a number."}, 400)
                if hospital.get_staff(sid) is None:
                    return self._send_json(
                        {"ok": False, "error": "Staff member not found."},
                        404)
                fields = {}
                for key in ("name", "role", "phone", "shift",
                            "department", "joining_date", "status",
                            "notes"):
                    if key in data and data[key] is not None:
                        fields[key] = data[key]
                if "role" in fields \
                        and str(fields["role"]).strip() not in STAFF_ROLES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Role must be one of: "
                         + ", ".join(STAFF_ROLES) + "."}, 400)
                if "shift" in fields \
                        and str(fields["shift"]).strip() \
                        not in STAFF_SHIFTS:
                    return self._send_json(
                        {"ok": False,
                         "error": "Shift must be one of: "
                         + ", ".join(STAFF_SHIFTS) + "."}, 400)
                if "status" in fields \
                        and str(fields["status"]).strip() \
                        not in STAFF_STATUSES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Status must be one of: "
                         + ", ".join(STAFF_STATUSES) + "."}, 400)
                if "salary" in data and data["salary"] is not None:
                    raw_salary = data["salary"]
                    if isinstance(raw_salary, float) \
                            and not raw_salary.is_integer():
                        return self._send_json(
                            {"ok": False,
                             "error": "Salary must be a whole number of"
                             " rupees."}, 400)
                    salary = _parse_int(raw_salary)
                    if salary is None or salary < 0:
                        return self._send_json(
                            {"ok": False,
                             "error": "Salary must be a whole number of"
                             " rupees (0 or more)."}, 400)
                    fields["salary"] = salary
                if not fields:
                    return self._send_json(
                        {"ok": False, "error": "Nothing to change."}, 400)
                try:
                    member = hospital.update_staff(
                        sid, user_role=role, **fields)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Staff #{sid} updated.",
                    "staff": member,
                })

            # ---- Step 18: add a ward. Body: {name, notes?}. A new
            # ward starts with no beds; Admin adds beds to it
            # afterwards. Admin only.
            if path == "/api/wards":
                if not can(role, "manage_wards"):
                    return self._forbidden(role)
                name = str(data.get("name", "")).strip()
                if not name:
                    return self._send_json(
                        {"ok": False,
                         "error": "Ward name is required."}, 400)
                try:
                    ward = hospital.add_ward(
                        name, notes=str(data.get("notes", "")).strip(),
                        created_by=self._user["username"],
                        user_role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Ward #{ward['id']} '{ward['name']}'"
                               " added — it has no beds yet.",
                    "ward": ward,
                })

            # ---- Step 18: edit a ward / add a bed / move a bed.
            # /api/wards/<id> edits name / notes; /api/wards/<id>/beds
            # adds a bed (it gets the next free bed number);
            # /api/wards/<id>/beds/<bed_no>/move moves a free bed to
            # another ward (body: {to_ward_id}). All Admin only.
            if path.startswith("/api/wards/"):
                if not can(role, "manage_wards"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/wards/").strip("/")
                parts = raw.split("/") if raw else []
                if not parts:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    wid = int(parts[0])
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Ward ID must be a number."}, 400)
                if hospital.get_ward(wid) is None:
                    return self._send_json(
                        {"ok": False, "error": "Ward not found."}, 404)
                if len(parts) == 1:
                    fields = {}
                    if data.get("name") is not None:
                        fields["name"] = data["name"]
                    if data.get("notes") is not None:
                        fields["notes"] = data["notes"]
                    if not fields:
                        return self._send_json(
                            {"ok": False, "error": "Nothing to change."},
                            400)
                    try:
                        ward = hospital.update_ward(
                            wid, user_role=role, **fields)
                    except PermissionError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 403)
                    except ValueError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    return self._send_json({
                        "ok": True,
                        "message": f"Ward #{wid} updated.",
                        "ward": ward,
                    })
                if len(parts) == 2 and parts[1] == "beds":
                    try:
                        bed_no = hospital.add_bed_to_ward(
                            wid, user_role=role)
                    except PermissionError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 403)
                    except ValueError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    ward = hospital.get_ward(wid)
                    return self._send_json({
                        "ok": True,
                        "message": f"Bed {bed_no} added to "
                                   f"{ward['name']}.",
                        "bed_no": bed_no,
                        "ward": ward,
                    })
                if len(parts) == 4 and parts[1] == "beds" \
                        and parts[3] == "move":
                    try:
                        bed_no = int(parts[2])
                    except ValueError:
                        return self._send_json(
                            {"ok": False,
                             "error": "Bed number must be a number."},
                            400)
                    to_ward_id = _parse_int(data.get("to_ward_id"))
                    if to_ward_id is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Ward ID must be a number."}, 400)
                    if hospital.get_ward(to_ward_id) is None:
                        return self._send_json(
                            {"ok": False, "error": "Ward not found."},
                            404)
                    try:
                        new_ward = hospital.move_bed(
                            bed_no, to_ward_id, user_role=role)
                    except PermissionError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 403)
                    except ValueError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    return self._send_json({
                        "ok": True,
                        "message": f"Bed {bed_no} moved to "
                                   f"{new_ward['name']}.",
                        "ward": new_ward,
                    })
                return self._send_json(
                    {"ok": False, "error": "Unknown endpoint."}, 404)

            # ---- Step 17: add a clinical record entry for a
            # patient. Body: {doctor_id, record_type, title,
            # details, date?, apt_id?, opd_visit_id?} — title and
            # details are both required. Admin + Doctor only (a
            # Doctor only for their own patients, under their own
            # doctor — Hospital enforces it); a Receptionist gets
            # 403.
            if path.startswith("/api/patients/") \
                    and path.endswith("/medical-records"):
                if not can(role, "manage_medical_records"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").removesuffix(
                    "/medical-records").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                doctor_id = str(data.get("doctor_id", "")).strip().upper()
                if not doctor_id:
                    return self._send_json(
                        {"ok": False,
                         "error": "Doctor ID is required."}, 400)
                if doctor_id not in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor not found."}, 404)
                record_type = str(
                    data.get("record_type", "")).strip() or "Consultation"
                if record_type not in RECORD_TYPES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Record type must be one of: "
                         + ", ".join(RECORD_TYPES) + "."}, 400)
                title = str(data.get("title", "")).strip()
                if not title:
                    return self._send_json(
                        {"ok": False,
                         "error": "Record title is required."}, 400)
                details = str(data.get("details", "")).strip()
                if not details:
                    return self._send_json(
                        {"ok": False,
                         "error": "Record details are required."}, 400)
                opd_visit_id = None
                if data.get("opd_visit_id") not in (None, ""):
                    opd_visit_id = _parse_int(data.get("opd_visit_id"))
                    if opd_visit_id is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "OPD visit ID must be a number."},
                            400)
                try:
                    record = hospital.add_medical_record(
                        pid, doctor_id, record_type, title, details,
                        apt_id=data.get("apt_id") or None,
                        opd_visit_id=opd_visit_id,
                        date=data.get("date") or None,
                        created_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Medical record #{record['id']} added — "
                               f"{record['record_type']}: "
                               f"{record['title']}.",
                    "medical_record": record,
                })

            # ---- Step 17: edit a clinical record entry. Body: any
            # of {record_type, title, details, date, apt_id,
            # opd_visit_id} — only the given fields change, the ID,
            # patient and doctor never change. Admin + Doctor (a
            # Doctor only their own entries — Hospital enforces it).
            if path.startswith("/api/medical-records/"):
                if not can(role, "manage_medical_records"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/medical-records/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    rid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Medical record ID must be a number."},
                        400)
                if hospital.get_medical_record(rid) is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Medical record not found."}, 404)
                fields = {}
                if "record_type" in data and data["record_type"] is not None:
                    record_type = str(data["record_type"]).strip()
                    if record_type not in RECORD_TYPES:
                        return self._send_json(
                            {"ok": False,
                             "error": "Record type must be one of: "
                             + ", ".join(RECORD_TYPES) + "."}, 400)
                    fields["record_type"] = record_type
                for key in ("title", "details", "date", "apt_id"):
                    if key in data and data[key] is not None:
                        fields[key] = data[key]
                if "opd_visit_id" in data \
                        and data["opd_visit_id"] is not None:
                    if data["opd_visit_id"] == "":
                        fields["opd_visit_id"] = None
                    else:
                        opd_visit_id = _parse_int(data["opd_visit_id"])
                        if opd_visit_id is None:
                            return self._send_json(
                                {"ok": False,
                                 "error": "OPD visit ID must be a number."},
                                400)
                        fields["opd_visit_id"] = opd_visit_id
                if not fields:
                    return self._send_json(
                        {"ok": False, "error": "Nothing to change."}, 400)
                try:
                    record = hospital.update_medical_record(
                        rid, role=role,
                        user_doctor_id=self._user.get("doctor_id"),
                        **fields)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Medical record #{rid} updated.",
                    "medical_record": record,
                })

            # ---- Edit Patient (Step 5): POST /api/patients/<id> with
            # any of {name, age, problem} — only the given fields
            # change, the ID never changes. Admin + Receptionist only.
            # Step 8: father_name, phone and gender can be changed the
            # same way ("" clears one, missing leaves it alone).
            # Step 20: blood_group and the emergency contact name +
            # phone work the same way.
            if path.startswith("/api/patients/"):
                if not can(role, "edit_patient"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/patients/").strip("/")
                if "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                name = data.get("name")
                problem = data.get("problem")
                age = data.get("age")
                if age is not None:
                    age = _parse_int(age)
                    if age is None:
                        return self._send_json(
                            {"ok": False, "error": "Age must be a number."}, 400)
                if name is not None:
                    name = str(name).strip()
                    if not name:
                        return self._send_json(
                            {"ok": False, "error": "Name cannot be empty."}, 400)
                if problem is not None:
                    problem = str(problem).strip()
                    if not problem:
                        return self._send_json(
                            {"ok": False, "error": "Problem cannot be empty."}, 400)
                father_name = data.get("father_name")
                phone = data.get("phone")
                gender = data.get("gender")
                blood_group = data.get("blood_group")
                emergency_contact_name = data.get("emergency_contact_name")
                emergency_contact_phone = data.get(
                    "emergency_contact_phone")
                if father_name is not None:
                    father_name = str(father_name).strip()
                if emergency_contact_name is not None:
                    emergency_contact_name = str(
                        emergency_contact_name).strip()
                if emergency_contact_phone is not None:
                    emergency_contact_phone = str(
                        emergency_contact_phone).strip()
                try:
                    if phone is not None:
                        phone = validate_phone(phone)
                    if gender is not None:
                        gender = validate_gender(gender)
                    if blood_group is not None:
                        blood_group = validate_blood_group(blood_group)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                try:
                    updated = hospital.edit_patient(
                        pid, name=name, age=age, problem=problem,
                        father_name=father_name, phone=phone, gender=gender,
                        blood_group=blood_group,
                        emergency_contact_name=emergency_contact_name,
                        emergency_contact_phone=emergency_contact_phone)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Patient updated.",
                    "patient": _serialize_patient(
                        hospital.patients_map[pid]),
                })

            # ---- Add Doctor
            if path == "/api/doctors":
                if not can(role, "add_doctor"):
                    return self._forbidden(role)
                doc_id = str(data.get("id", "")).strip().upper()
                name = str(data.get("name", "")).strip()
                spec = str(data.get("spec", "")).strip()
                fee = _parse_int(data.get("fee"))
                if fee is None:
                    return self._send_json(
                        {"ok": False, "error": "Fee must be a number."}, 400)
                if fee < 0:
                    return self._send_json(
                        {"ok": False, "error": "Fee cannot be negative."}, 400)
                if not doc_id or not name or not spec:
                    return self._send_json(
                        {"ok": False, "error": "ID, Name and Specialty are required."}, 400)
                if doc_id in hospital.doctors_map:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID already exists."}, 400)
                hospital.doctors_map[doc_id] = {
                    "id": doc_id, "name": name, "spec": spec, "fee": fee,
                    "queue": PriorityQueue(),
                }
                hospital.shift_q.enqueue(f"{doc_id} - {name}")
                hospital.save()
                return self._send_json({
                    "ok": True, "message": "Doctor added.",
                    "doctor": _serialize_doctor(hospital.doctors_map[doc_id]),
                })

            # ---- Step 11: save a doctor's availability (Admin only).
            # working_days is e.g. ["Mon","Tue","Wed","Thu","Fri"];
            # breaks is e.g. ["13:00-14:00"].
            if path == "/api/availability":
                if not can(role, "manage_availability"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                duration = _parse_int(data.get("duration_minutes"))
                if duration is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Consultation duration must be a number of minutes."}, 400)
                try:
                    record = hospital.set_doctor_availability(
                        doc_id, data.get("working_days"),
                        data.get("start_time"), data.get("end_time"),
                        duration, data.get("breaks"), role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Availability saved.",
                    "availability": record,
                })

            # ---- Step 11: clear a doctor's availability (Admin only)
            # — back to "not set", so any time is allowed again.
            if path == "/api/availability/clear":
                if not can(role, "manage_availability"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                try:
                    cleared = hospital.clear_doctor_availability(
                        doc_id, role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": "Availability cleared."
                    if cleared else "No availability was set.",
                    "cleared": cleared,
                })

            # ---- Step 11: add leave for a doctor — Admin for any
            # doctor, a Doctor only for themself (Hospital enforces
            # the fine rule — 403 otherwise).
            if path == "/api/leaves":
                if not can(role, "manage_leave"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                try:
                    row = hospital.add_doctor_leave(
                        doc_id, data.get("start_date"),
                        data.get("end_date"), data.get("reason", ""),
                        role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Leave added.", "leave": row,
                })

            # ---- Step 11: delete one leave row (Admin any, Doctor
            # only their own).
            if path.startswith("/api/leaves/") and path.endswith("/delete"):
                if not can(role, "manage_leave"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/leaves/").removesuffix("/delete").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    hospital.delete_doctor_leave(
                        raw, role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Leave deleted.",
                })

            # ---- Step 11: add a hospital holiday (Admin only).
            if path == "/api/holidays":
                if not can(role, "manage_holidays"):
                    return self._forbidden(role)
                try:
                    row = hospital.add_holiday(
                        data.get("date"), data.get("name"), role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Holiday added.",
                    "holiday": row,
                })

            # ---- Step 11: delete one holiday (Admin only).
            if path.startswith("/api/holidays/") and path.endswith("/delete"):
                if not can(role, "manage_holidays"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/holidays/").removesuffix("/delete").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    hospital.delete_holiday(raw, role=role)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True, "message": "Holiday deleted.",
                })

            # ---- Book Appointment (Step 4: date/time — date empty =
            # today, time empty = no fixed time; bad values get a 400)
            # Step 8: a Type (General / Follow-up / Emergency —
            # Emergency books an E- token), a Reason, Notes and a
            # Status (Pending or Confirmed), and either "patient_id"
            # for an existing patient or a "new_patient" object to
            # register one inline (its ID is auto-assigned when left
            # out). The reply carries the full appointment, including
            # its auto-generated Appointment ID (APT-0001, ...).
            if path == "/api/appointments":
                if not can(role, "book_appointment"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                # ---- Patient: existing, or register one inline.
                new_patient = data.get("new_patient")
                pid = None
                if isinstance(new_patient, dict):
                    try:
                        np_age = _parse_int(new_patient.get("age"))
                        if np_age is None:
                            raise ValueError(
                                "Age must be a number.")
                        np_name, np_age, np_problem = validate_patient_details(
                            new_patient.get("name"), np_age,
                            new_patient.get("problem"))
                        np_phone = validate_phone(
                            new_patient.get("phone", ""))
                        np_gender = validate_gender(
                            new_patient.get("gender", ""))
                        np_blood = validate_blood_group(
                            new_patient.get("blood_group", ""))
                    except ValueError as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    np_id = _parse_int(new_patient.get("id"))
                    if np_id is not None:
                        if np_id <= 0:
                            return self._send_json(
                                {"ok": False,
                                 "error": "Patient ID must be a positive number."}, 400)
                        if np_id in hospital.patients_map:
                            return self._send_json(
                                {"ok": False,
                                 "error": "ID already exists."}, 400)
                        pid = np_id
                    else:
                        pid = hospital.next_patient_id()
                    np_father = str(
                        new_patient.get("father_name", "") or "").strip()
                    np_emergency_name = str(
                        new_patient.get("emergency_contact_name", "")
                        or "").strip()
                    np_emergency_phone = str(
                        new_patient.get("emergency_contact_phone", "")
                        or "").strip()
                else:
                    pid = _parse_int(data.get("patient_id"))
                    if pid is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Patient ID must be a number, or send new_patient."}, 400)
                # ---- Type (decides the token), status, reason, notes.
                # When no type is given, the old "emergency" flag
                # still decides it (Emergency -> E- token) so older
                # callers keep working.
                if data.get("type") not in (None, ""):
                    appt_type = str(data.get("type")).strip()
                    if appt_type not in APPOINTMENT_TYPES:
                        return self._send_json(
                            {"ok": False,
                             "error": "Type must be General, Follow-up or Emergency."}, 400)
                else:
                    appt_type = "Emergency" if bool(
                        data.get("emergency")) else "General"
                is_emg = appt_type == "Emergency"
                status = str(
                    data.get("status", "Pending") or "Pending").strip()
                if status not in BOOKING_STATUSES:
                    return self._send_json(
                        {"ok": False,
                         "error": "Status at booking must be Pending or Confirmed."}, 400)
                reason = str(data.get("reason", "") or "").strip()
                notes = str(data.get("notes", "") or "").strip()
                try:
                    appt_date, appt_time = validate_appt_datetime(
                        data.get("date"), data.get("time"))
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                doc = hospital.doctors_map.get(doc_id)
                if not doc:
                    return self._send_json(
                        {"ok": False, "error": "Invalid doctor ID."}, 400)
                # Everything is checked BEFORE the new patient is
                # registered, so a failed booking never leaves a stray
                # patient behind.
                # ---- Step 11: availability — holiday, leave, working
                # day/hours, break, and the (now duration-aware)
                # double-booking guard. The 400 says exactly why.
                try:
                    block_reason = hospital.check_availability(
                        doc_id, appt_date, appt_time)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                if block_reason is not None:
                    return self._send_json(
                        {"ok": False, "error": block_reason}, 400)
                if isinstance(new_patient, dict):
                    if pid not in hospital.patients_map:
                        hospital.add_patient(
                            pid, np_name, np_age, np_problem,
                            father_name=np_father, phone=np_phone,
                            gender=np_gender, blood_group=np_blood,
                            emergency_contact_name=np_emergency_name,
                            emergency_contact_phone=np_emergency_phone)
                    pat = hospital.patients_map[pid]
                else:
                    pat = hospital.patients_map.get(pid)
                    if not pat:
                        return self._send_json(
                            {"ok": False, "error": "Invalid patient ID."}, 400)
                # ---- Step 11: the availability was already checked
                # above (before the new patient was registered), and
                # book_appointment checks it again — a refused booking
                # never leaves a stray patient behind.
                token = hospital.book_appointment(
                    doc_id, pid, is_emg, appt_date, appt_time,
                    appt_type=appt_type, reason=reason, notes=notes,
                    status=status)
                if token is None:
                    return self._send_json(
                        {"ok": False, "error": "Could not book appointment."}, 400)
                appt = hospital.get_appointment(doc_id, token)
                when = appt_date + (f" {appt_time}" if appt_time else "")
                return self._send_json({
                    "ok": True,
                    "message": f"Booked {appt['apt_id']} ({token}) for {pat['name']} ({when}).",
                    "token": token, "apt_id": appt["apt_id"],
                    "appointment": appt,
                    "doctor": doc["name"],
                    "department": doc["spec"],
                    "patient": pat["name"], "fee": doc["fee"],
                    "emergency": is_emg,
                    "date": appt_date, "time": appt_time,
                    "status": appt["status"],
                })

            # ---- Step 6: change an appointment's status.
            # Admin/Receptionist: any status, any queue. Doctor: only
            # their own queue, only Checked In / In Progress /
            # Completed — Hospital.update_status enforces it (403).
            if path.startswith("/api/appointments/") and path.endswith("/status"):
                if not can(role, "update_appointment_status"):
                    return self._forbidden(role)
                parts = path.removeprefix("/api/appointments/").removesuffix("/status").strip("/").split("/")
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                doc_id = parts[0].strip().upper()
                token = parts[1].strip().upper()
                new_status = str(data.get("status", "")).strip()
                if not new_status:
                    return self._send_json(
                        {"ok": False, "error": "Status is required."}, 400)
                try:
                    updated = hospital.update_status(
                        doc_id, token, new_status,
                        changed_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Status updated: {token} is now {updated['status']}.",
                    "appointment": updated,
                    "history": hospital.appointment_history(doc_id, token),
                })

            # ---- Step 19: OPD display — call the next token for a
            # doctor. Admin/Receptionist: any doctor. Doctor: only
            # their own queue — Hospital.call_next enforces it (403).
            # A 400 says plainly why nothing was called (already
            # serving a token, or nobody waiting).
            if path == "/api/display/call-next":
                if not can(role, "call_display_token"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                if not doc_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."},
                        400)
                try:
                    called = hospital.call_next(
                        doc_id, changed_by=self._user["username"],
                        role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Now serving {called['token']} "
                               f"({called['patient_name']}) with "
                               f"{called['doctor_name']}.",
                    "appointment": called,
                })

            # ---- Step 19: OPD display — call the token being served
            # again (re-announce it). Nothing changes: no status
            # change, no history row. A 400 when nobody is being
            # served right now.
            if path == "/api/display/call-again":
                if not can(role, "call_display_token"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                if not doc_id:
                    return self._send_json(
                        {"ok": False, "error": "Doctor ID is required."},
                        400)
                try:
                    serving = hospital.call_again(
                        doc_id, role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Calling again: {serving['token']} "
                               f"({serving['patient_name']}) — "
                               f"{serving['doctor_name']} ke paas "
                               "jayen.",
                    "appointment": serving,
                })

            # ---- Step 19: OPD display — complete the token being
            # served, the same status change as elsewhere
            # (Completed). Takes an APT ID, or a doctor ID + token.
            # Admin/Receptionist: any doctor. Doctor: only their own
            # queue — Hospital.update_status enforces it (403).
            if path == "/api/display/complete":
                if not can(role, "call_display_token"):
                    return self._forbidden(role)
                apt_id = str(data.get("apt_id", "")).strip()
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                token = str(data.get("token", "")).strip().upper()
                if apt_id:
                    doc, appt = hospital.get_appointment_by_id(apt_id)
                    if doc is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Appointment not found."}, 404)
                    doc_id, token = doc["id"], appt["token"]
                elif doc_id and token:
                    appt = hospital.get_appointment(doc_id, token)
                    if appt is None:
                        return self._send_json(
                            {"ok": False,
                             "error": "Appointment not found."}, 404)
                else:
                    return self._send_json(
                        {"ok": False,
                         "error": "Send an APT ID, or a doctor ID and "
                                  "a token."}, 400)
                try:
                    updated = hospital.update_status(
                        doc_id, token, "Completed",
                        changed_by=self._user["username"], role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"{updated['token']} completed — "
                               f"{updated['doctor_name']} is free "
                               "for the next token.",
                    "appointment": updated,
                })

            # ---- Step 9: edit an appointment's date/time/type/
            # reason/notes. Admin/Receptionist only (a Doctor gets
            # 403 — they update the consultation status, never the
            # details). Only the keys sent change; a reschedule
            # re-runs the double-booking guard, and a type change
            # that flips the priority changes it in place and
            # re-orders the queue (token, APT ID and history kept).
            if path.startswith("/api/appointments/by-id/") and path.endswith("/edit"):
                if not can(role, "edit_appointment"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/appointments/by-id/").removesuffix("/edit").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                apt_id = urllib.parse.unquote(raw)
                mapping = {"date": "date", "time": "time",
                           "type": "appt_type", "reason": "reason",
                           "notes": "notes"}
                kwargs = {param: data[key] for key, param in mapping.items()
                          if key in data}
                # Unknown APT ID is a 404, not a 400 (the same rule as
                # the details endpoint).
                if hospital.get_appointment_by_id(apt_id)[0] is None:
                    return self._send_json(
                        {"ok": False, "error": "Appointment not found."}, 404)
                try:
                    updated = hospital.edit_appointment(
                        apt_id, role=role,
                        user_doctor_id=self._user.get("doctor_id"), **kwargs)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Appointment {updated['apt_id'] or updated['token']} updated.",
                    "appointment": updated,
                })

            # ---- Beds: assign / free
            if path == "/api/beds/assign":
                if not can(role, "manage_beds"):
                    return self._forbidden(role)
                bed_no = _parse_int(data.get("bed"))
                pid = _parse_int(data.get("patient_id"))
                if bed_no is None or pid is None:
                    return self._send_json(
                        {"ok": False, "error": "Bed and Patient ID must be numbers."}, 400)
                idx = bed_no - 1
                # Step 18: the bed must exist (beds are no longer
                # always 1-10 — wards own the bed list).
                if hospital.wards.ward_id_of_bed(bed_no) is None:
                    return self._send_json(
                        {"ok": False,
                         "error": f"Bed {bed_no} does not exist."}, 400)
                if hospital.beds[idx] != 0:
                    return self._send_json(
                        {"ok": False, "error": "That bed is already occupied."}, 400)
                if pid not in hospital.patients_map:
                    return self._send_json(
                        {"ok": False, "error": "Patient not found."}, 404)
                hospital.beds[idx] = pid
                hospital.undo_stack.push(("BED", idx, 0))
                hospital.save()
                return self._send_json({
                    "ok": True, "message": f"Bed {bed_no} assigned to patient {pid}."})

            if path == "/api/beds/free":
                if not can(role, "manage_beds"):
                    return self._forbidden(role)
                bed_no = _parse_int(data.get("bed"))
                if bed_no is None:
                    return self._send_json(
                        {"ok": False, "error": "Bed must be a number."}, 400)
                idx = bed_no - 1
                # Step 18: the bed must exist (beds are no longer
                # always 1-10 — wards own the bed list).
                if hospital.wards.ward_id_of_bed(bed_no) is None:
                    return self._send_json(
                        {"ok": False,
                         "error": f"Bed {bed_no} does not exist."}, 400)
                if hospital.beds[idx] == 0:
                    return self._send_json(
                        {"ok": False, "error": "That bed is already free."}, 400)
                old_pid = hospital.beds[idx]
                hospital.beds[idx] = 0
                hospital.undo_stack.push(("BED", idx, old_pid))
                hospital.save()
                return self._send_json({
                    "ok": True, "message": f"Bed {bed_no} freed (was patient {old_pid})."})

            # ---- Undo
            if path == "/api/undo":
                if not can(role, "undo"):
                    return self._forbidden(role)
                last = _undo_last()
                if not last:
                    return self._send_json(
                        {"ok": False, "error": "Nothing to undo."}, 400)
                hospital.undo()
                return self._send_json({
                    "ok": True, "message": f"Undid {last[0]}.",
                    "undid": last,
                })

            # ---- Pharmacy: add token / serve
            if path == "/api/pharmacy":
                if not can(role, "pharmacy"):
                    return self._forbidden(role)
                token = str(data.get("token", "")).strip()
                if not token:
                    return self._send_json(
                        {"ok": False, "error": "Token or Name is required."}, 400)
                hospital.pharmacy_q.enqueue(token)
                hospital.save()
                return self._send_json(
                    {"ok": True, "message": f"Token '{token}' added to pharmacy queue."})

            if path == "/api/pharmacy/serve":
                if not can(role, "pharmacy"):
                    return self._forbidden(role)
                served = hospital.pharmacy_q.dequeue()
                if served is not None:
                    hospital.save()
                if served is None:
                    return self._send_json(
                        {"ok": False, "error": "Pharmacy queue is empty."}, 400)
                return self._send_json(
                    {"ok": True, "message": f"Served: {served}", "served": served})

            # ---- Shifts: rotate
            if path == "/api/shifts/rotate":
                if not can(role, "rotate_shift"):
                    return self._forbidden(role)
                now = hospital.shift_q.rotate()
                if now is not None:
                    hospital.save()
                if now is None:
                    return self._send_json(
                        {"ok": False, "error": "No shifts to rotate."}, 400)
                return self._send_json(
                    {"ok": True, "message": f"Now on duty: {now}", "on_duty": now})

            # ---- Step 3: Billing (create/change: Admin + Receptionist;
            # reading is open to every role — see _api_get above)
            if path == "/api/bills":
                if not can(role, "create_bill"):
                    return self._forbidden(role)
                doc_id = str(data.get("doctor_id", "")).strip().upper()
                token = str(data.get("token", "")).strip().upper()
                pid = _parse_int(data.get("patient_id"))
                if pid is None:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                if not doc_id or not token:
                    return self._send_json(
                        {"ok": False,
                         "error": "Doctor ID and Token are required."}, 400)
                try:
                    bill = hospital.create_bill(pid, doc_id, token)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Bill #{bill['id']} created — Rs {bill['total']}.",
                    "bill": bill,
                })

            if path.startswith("/api/bills/") and path.endswith("/charges"):
                if not can(role, "manage_bills"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/bills/").removesuffix("/charges").strip("/")
                try:
                    bill_id = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Bill ID must be a number."}, 400)
                label = str(data.get("label", "")).strip()
                amount = _parse_int(data.get("amount"))
                if not label:
                    return self._send_json(
                        {"ok": False, "error": "Charge label is required."}, 400)
                if amount is None:
                    return self._send_json(
                        {"ok": False, "error": "Amount must be a number."}, 400)
                try:
                    bill = hospital.billing.add_charge(bill_id, label, amount)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Charge added. Bill #{bill_id} total is now Rs {bill['total']}.",
                    "bill": bill,
                })

            if path.startswith("/api/bills/") and (
                    path.endswith("/pay") or path.endswith("/unpay")):
                if not can(role, "manage_bills"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/bills/")
                raw = raw.removesuffix("/pay").removesuffix("/unpay").strip("/")
                try:
                    bill_id = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Bill ID must be a number."}, 400)
                try:
                    bill = (hospital.billing.mark_paid(bill_id)
                            if path.endswith("/pay")
                            else hospital.billing.mark_unpaid(bill_id))
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Bill #{bill_id} is now {bill['status']}.",
                    "bill": bill,
                })

            # ---- Step 12: mark one notification read. A Doctor may
            # only mark their own queue's notifications (an invisible
            # one is a 404, not a 403 — it does not exist for them).
            if path.startswith("/api/notifications/") and path.endswith("/read"):
                raw = path.removeprefix("/api/notifications/").removesuffix("/read").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    marked = hospital.mark_notification_read(
                        raw, role=role,
                        user_doctor_id=self._user.get("doctor_id"))
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                if not marked:
                    return self._send_json(
                        {"ok": False,
                         "error": "Notification not found."}, 404)
                return self._send_json({
                    "ok": True, "message": "Notification marked read.",
                    "unread_count":
                        hospital.unread_notifications_count(
                            role=role,
                            user_doctor_id=self._user.get("doctor_id")),
                })

            # ---- Step 12: mark every visible notification read.
            if path == "/api/notifications/read-all":
                count = hospital.mark_all_notifications_read(
                    role=role,
                    user_doctor_id=self._user.get("doctor_id"))
                return self._send_json({
                    "ok": True,
                    "message": f"{count} notification(s) marked read.",
                    "marked": count, "unread_count": 0,
                })

            # ---- Step 13: dispense a prescription at the pharmacy.
            # Body: {positions?: [0-based item numbers]} — None means
            # all items. Admin + Receptionist only (a Doctor gets
            # 403); a double dispense is refused with a 400.
            if path.startswith("/api/prescriptions/") and path.endswith("/dispense"):
                if not can(role, "dispense_prescription"):
                    return self._forbidden(role)
                raw = path.removeprefix("/api/prescriptions/").removesuffix("/dispense").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    rid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Prescription ID must be a number."}, 400)
                positions = data.get("positions")
                if positions is not None:
                    if not isinstance(positions, list) \
                            or any(not isinstance(p, int) or isinstance(p, bool)
                                   for p in positions):
                        return self._send_json(
                            {"ok": False,
                             "error": "positions must be a list of item numbers."}, 400)
                try:
                    rx = hospital.dispense_prescription(
                        rid, dispensed_by=self._user["username"], role=role,
                        positions=positions)
                except PermissionError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 403)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Prescription #{rid} is now {rx['status']} "
                               f"({rx['dispensed_count']}/{rx['total_items']}"
                               " items dispensed).",
                    "prescription": rx,
                })

        return self._send_json(
            {"ok": False, "error": "Unknown endpoint."}, 404)


    # --------------------------------------------------------- DELETE
    def do_DELETE(self) -> None:  # noqa: N802
        """DELETE /api/patients/<id> (Step 5, Admin only).

        The dashboard asks for confirmation before calling this — the
        server itself just deletes: patient record + notes + queued
        appointments go away, their bed is freed, their bills are KEPT.
        """
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            return self._send_json(
                {"ok": False, "error": "Unknown endpoint."}, 404)
        user = _session_user(self)
        if user is None:
            return self._send_json(
                {"ok": False, "error": "Please log in first."}, 401)
        self._user = user
        with state_lock:
            # ---- Step 14: delete a lab test from the catalogue
            # (Admin only; refused when any order references it).
            if path.startswith("/api/lab/tests/"):
                if not can(user["role"], "manage_lab_tests"):
                    return self._forbidden(user["role"])
                raw = path.removeprefix("/api/lab/tests/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    tid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Lab test ID must be a number."}, 400)
                try:
                    hospital.delete_lab_test(tid, role=user["role"])
                except (ValueError, PermissionError) as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 400)
                return self._send_json({
                    "ok": True,
                    "message": f"Lab test #{tid} deleted.",
                })
            # ---- Step 16: delete a staff member (Admin only).
            # The dashboard asks for confirmation before calling
            # this — the server itself just deletes that one record:
            # patients, doctors, appointments and bills are never
            # touched.
            if path.startswith("/api/staff/"):
                if not can(user["role"], "manage_staff"):
                    return self._forbidden(user["role"])
                raw = path.removeprefix("/api/staff/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    sid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Staff ID must be a number."}, 400)
                removed = hospital.delete_staff(sid,
                                                user_role=user["role"])
                if removed is None:
                    return self._send_json(
                        {"ok": False, "error": "Staff member not found."},
                        404)
                return self._send_json({
                    "ok": True,
                    "message": f"Staff #{sid} ({removed['name']})"
                               " deleted.",
                })
            # ---- Step 18: delete a ward / remove a bed. A ward can
            # only be deleted when it has no beds at all (occupied
            # beds and active admissions refuse first, with a plain
            # message); a bed can only be removed while it is free.
            # Admin only.
            if path.startswith("/api/wards/"):
                if not can(user["role"], "manage_wards"):
                    return self._forbidden(user["role"])
                raw = path.removeprefix("/api/wards/").strip("/")
                parts = raw.split("/") if raw else []
                if not parts:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    wid = int(parts[0])
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Ward ID must be a number."}, 400)
                if hospital.get_ward(wid) is None:
                    return self._send_json(
                        {"ok": False, "error": "Ward not found."}, 404)
                if len(parts) == 1:
                    try:
                        removed = hospital.delete_ward(
                            wid, user_role=user["role"])
                    except (ValueError, PermissionError) as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    if removed is None:
                        return self._send_json(
                            {"ok": False, "error": "Ward not found."},
                            404)
                    return self._send_json({
                        "ok": True,
                        "message": f"Ward '{removed['name']}' deleted.",
                    })
                if len(parts) == 3 and parts[1] == "beds":
                    try:
                        bed_no = int(parts[2])
                    except ValueError:
                        return self._send_json(
                            {"ok": False,
                             "error": "Bed number must be a number."},
                            400)
                    try:
                        removed = hospital.remove_bed(
                            bed_no, user_role=user["role"])
                    except (ValueError, PermissionError) as exc:
                        return self._send_json(
                            {"ok": False, "error": str(exc)}, 400)
                    if removed is None:
                        return self._send_json(
                            {"ok": False,
                             "error": f"Bed {bed_no} does not exist."},
                            404)
                    return self._send_json({
                        "ok": True,
                        "message": f"Bed {bed_no} removed.",
                    })
                return self._send_json(
                    {"ok": False, "error": "Unknown endpoint."}, 404)
            # ---- Step 17: delete a clinical record entry (Admin
            # only). The dashboard asks for confirmation before
            # calling this — the server itself just deletes that one
            # entry: the patient, appointments, lab orders,
            # prescriptions and everything else are never touched.
            if path.startswith("/api/medical-records/"):
                if not can(user["role"], "delete_medical_record"):
                    return self._forbidden(user["role"])
                raw = path.removeprefix("/api/medical-records/").strip("/")
                if not raw or "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    rid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False,
                         "error": "Medical record ID must be a number."},
                        400)
                removed = hospital.delete_medical_record(
                    rid, role=user["role"])
                if removed is None:
                    return self._send_json(
                        {"ok": False,
                         "error": "Medical record not found."}, 404)
                return self._send_json({
                    "ok": True,
                    "message": f"Medical record #{rid} "
                               f"({removed['title']}) deleted.",
                })
            if path.startswith("/api/patients/"):
                if not can(user["role"], "delete_patient"):
                    return self._forbidden(user["role"])
                raw = path.removeprefix("/api/patients/").strip("/")
                if "/" in raw:
                    return self._send_json(
                        {"ok": False, "error": "Unknown endpoint."}, 404)
                try:
                    pid = int(raw)
                except ValueError:
                    return self._send_json(
                        {"ok": False, "error": "Patient ID must be a number."}, 400)
                try:
                    removed = hospital.delete_patient(pid)
                except ValueError as exc:
                    return self._send_json(
                        {"ok": False, "error": str(exc)}, 404)
                return self._send_json({
                    "ok": True,
                    "message": f"Patient {removed['name']} (#{pid}) deleted.",
                    "deleted": removed,
                })
        return self._send_json(
            {"ok": False, "error": "Unknown endpoint."}, 404)


def main() -> None:
    parser = argparse.ArgumentParser(description="Hospital Management System")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    try:
        server = _ReusableThreadingHTTPServer((args.host, args.port), HospitalRequestHandler)
    except OSError as err:
        print(f"\n[ERROR] Port {args.port} pehle se use ho raha hai (already in use).")
        print("Hal (Solutions):")
        print(f"  1. Pehle chalte hue terminal ko Ctrl+C daba kar band karein.")
        print(f"  2. Ya doosre port par chalayein: python server.py --port 8080\n")
        return
    url = f"http://{args.host}:{args.port}"
    print(f"Hospital Management System running at {url}")
    print("Press Ctrl+C to stop.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
