"""Hospital Management System — core logic (data structures + operations).

Step 1 (SQLite): the Hospital can now be opened with a database file
(``Hospital(db_path="hospital.db")``) — every change is saved at once and
loaded back on the next start, so data survives a restart. With no
``db_path`` it works exactly as before: fully in memory, nothing written.
The undo stack is session-only and starts empty after a restart.

Step 3 (Billing + Reports): patients remember the date they registered
and appointments remember the date they were booked, so the daily
report can count "today" honestly. Bills live in ``hospital.billing``
(see billing.py) and are created from a booked appointment — the first
line item is that appointment's consultation fee.

Step 4 (Appointment Date & Time): every appointment also carries the
date and time it is SCHEDULED for (fields 8 and 9 of the heap row).
The booking date (field 7) is when the token was issued; the
appointment date/time is when the patient should come. The queue order
is unchanged — Emergency still comes first; date/time is for
scheduling and display only. ``appointments_for_date`` / ``doctor_schedule``
list appointments for a given day, sorted by time, then priority.

Step 5 (Patient Search / Edit / Delete): ``search_patients`` finds
patients by part of their name (case-insensitive); ``edit_patient``
changes name/age/problem (the ID never changes, and a renamed
patient's queued appointments show the new name); ``delete_patient``
removes the record + notes + queued appointments and frees their bed,
while their bills are KEPT as financial records.

Step 6 (Appointment Statuses + History): every appointment carries a
status — Pending, Confirmed, Checked In, In Progress, Completed,
Cancelled or No Show — as the 10th field of the heap row. New
appointments start Pending; old rows (before Step 6) load as Pending.
Every status change is written to the status-history table (see
status_history.py) with the old/new status, the user who changed it
and the time — the history is an audit trail and is never deleted,
even when the patient or the appointment goes away. Booking refuses
a double booking: the same doctor cannot have two ACTIVE
appointments (anything except Cancelled / No Show) at the same date
and time. Doctors may only move their OWN queue's appointments to
Checked In, In Progress or Completed; Admin and Receptionist may set
any status.

Step 8 (Book Appointment form): patients also carry Father Name,
Phone and Gender; a booking carries an auto-generated unique
Appointment ID (APT-0001, sequential, counter kept in the database),
a Type (General / Follow-up / Emergency — Emergency means an E-
token, the others an N- token), a Reason for Visit, Additional Notes,
and a Status chosen at booking (Pending or Confirmed). The heap row
grew to 14 fields: (priority, seq, token, pid, name, fee,
booked_date, appt_date, appt_time, status, apt_id, appt_type,
reason, notes). Old rows load with the new fields empty — their
APT ID is None and their type reads as General.

Step 9 (Appointments table + details page): ``list_appointments``
lists every appointment with server-side search (patient name, APT
ID, token), filters (date, doctor, department, status), sorting and
pagination; ``get_appointment_by_id`` / ``appointment_detail`` find
one appointment by its APT ID (rows booked before Step 8 have none —
"D1:N-1", doctor + token, works for those) with the patient, the
doctor, the payment status from billing and the status history;
``edit_appointment`` changes date/time/type/reason/notes — a
reschedule re-runs the Step 6 double-booking guard, and a type
change that flips the priority (Emergency <-> the others) changes
the priority in place and re-orders the queue — the token, the
APT ID, the booked date, the status and the history all stay put. The table exports as CSV (``appointments_to_csv``)
and as a PDF (see pdf_export.py) — both respect the active filters.

Step 10 (Appointment Calendar): ``calendar_appointments`` lists every
appointment in an inclusive date range (doctor/department filters,
untimed rows included, undated rows excluded); the CLI month grid and
the web Day/Week/Month views read from it.

Step 11 (Doctor Availability & Scheduling): each doctor has a working
pattern — working days, daily hours, breaks, consultation duration
(see availability.py) — plus per-doctor leave and hospital-wide
holidays. ``check_availability`` refuses a booking outside them
(holiday, leave, non-working day, outside hours, inside a break, or
an overlapping appointment — the Step 6 guard is now duration-aware,
so a 30-minute appointment at 09:00 also blocks 09:15) and is
enforced by ``book_appointment`` and by reschedules in
``edit_appointment``. A doctor with no pattern set has no hours to
enforce — any time is allowed, and the booking form says so plainly.
``availability_slots`` lists the bookable start times for a doctor on
a date (working hours minus breaks, in duration steps, booked ones
marked). Admin manages patterns and holidays; a Doctor may add or
delete only their OWN leave.

Step 12 (Notifications + Reports & Analytics): every booking,
cancellation, reschedule and status change writes an in-app
notification (see notifications.py) — the dashboard bell shows the
real unread ones, with tomorrow's appointments reminded about once
each, and doctor schedule changes (availability, leave, holidays)
notify too. ``appointment_report`` computes daily / weekly / monthly
figures (totals, by status, rates, per-doctor and per-department
breakdowns, revenue from Paid bills, per-day series, cancelled and
no-show lists) and exports as CSV (``report_to_csv``) or PDF (see
pdf_export.py).

Step 13 (Discharge + Prescription): a patient can be discharged —
their bed frees up at once and the discharge (who, when, from which
bed, why) is recorded in ``discharges`` (see discharge.py); a
discharge from care without a bed is recorded the same way, with no
bed to free. Unpaid bills never block a discharge — they are shown
as a warning instead. A doctor writes a prescription — medicines as
line items (medicine, dose, timing, duration) linked to the patient,
the prescribing doctor and optionally one appointment — and the
pharmacy dispenses it, item by item or whole; a prescription is
``Active`` until every item is dispensed, then ``Dispensed``. Admin
discharges anyone and prescribes for anyone; a Doctor only
discharges/prescribes their OWN patients (an appointment under their
linked doctor) and never dispenses; a Receptionist cannot discharge
or prescribe but CAN dispense and view the records.

Step 14 (Laboratory Management): the first of the dashboard "Soon"
modules. Admin keeps a catalogue of lab tests (name, category —
Blood / Urine / Imaging / Other — price, normal range as plain text,
notes); the catalogue starts empty and a test with orders can never
be deleted. A lab order is one test ordered for one patient, linked
to the ordering doctor and optionally one appointment; the test's
price and normal range are copied into the order, so later catalogue
edits never rewrite history. An order moves Ordered -> Sample
Collected -> Completed (a result finishes it) and can be Cancelled
from Ordered or Sample Collected. Entering a result auto-flags it
Normal / High / Low when both the value and the range are numeric; a
text result ("Negative") is saved with no flag. Admin orders anyone
and enters any result; a Doctor only orders/enters results for their
OWN patients (and only their own orders); a Receptionist collects
samples and views — never orders or enters results. Lab counts and
lab revenue (Completed orders' prices) feed the Reports & Analytics.

Step 20 (QR Patient Card): every patient gets a printable card —
hospital name, patient name + ID, age/gender, blood group,
emergency contact, and a QR code. The QR payload is
``{origin}/patient/<id>`` and carries NO medical data — only the
patient ID and the server address. Patients carry three optional
fields: ``blood_group`` (one of A+, A-, B+, B-, AB+, AB-, O+, O-
or blank, checked by ``validate_blood_group``), ``emergency_contact_name``
and ``emergency_contact_phone`` (free text); old patients load with
blanks. ``patient_qr_card`` returns the card dict + payload + QR
SVG (the QR itself is encoded by ``qr_code.py`` — a real encoder,
byte mode, EC level M, versions 1-10, Reed-Solomon error
correction); a Doctor asking for a patient who is not theirs gets
a PermissionError. The CLI menu 34 writes a printable card HTML
file (``patient-card-<id>.html``) with the QR embedded as inline
SVG.
"""

import csv
import datetime
import getpass
import heapq
import io
import os
import re

from auth import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthStore, can
from availability import (Availability, WEEKDAY_NAMES, minutes_to_time,
                          time_to_minutes, weekday_name)
from billing import Billing
from database import Database
from discharge import DischargeStore
from laboratory import LAB_CATEGORIES, LAB_ORDER_STATUSES, LabStore
from opd_ipd import IPD_ADMISSION_STATUSES, OPD_VISIT_STATUSES, OPDIPDStore
from notifications import Notifications
from pdf_export import report_pdf
from qr_code import (DEFAULT_ORIGIN, encode_qr, patient_card_html,
                     patient_card_url)
from staff import STAFF_ROLES, STAFF_SHIFTS, STAFF_STATUSES, StaffStore
from medical_records import RECORD_TYPES, MedicalRecordStore
from status_history import StatusHistory
from wards import DEFAULT_WARDS, WardStore

# Step 6: appointment statuses. "Pending" is the default for a new
# booking; old rows (booked before Step 6) load as Pending too.
APPOINTMENT_STATUSES = ("Pending", "Confirmed", "Checked In",
                        "In Progress", "Completed", "Cancelled", "No Show")
# Statuses a Doctor may set — only on their OWN queue (Admin and
# Receptionist may set any status on any doctor's queue).
DOCTOR_STATUSES = ("Checked In", "In Progress", "Completed")
# Statuses that may be chosen AT BOOKING time (Step 8) — anything
# else (Checked In, In Progress, Completed, Cancelled, No Show) only
# makes sense as a later update, never as a fresh booking.
BOOKING_STATUSES = ("Pending", "Confirmed")
# Step 8: appointment types. "Emergency" books an E- token (first in
# the queue); General and Follow-up book an N- token.
APPOINTMENT_TYPES = ("General", "Follow-up", "Emergency")
# Step 8: patient genders.
GENDERS = ("Male", "Female", "Other")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]*$")


def validate_phone(phone):
    """Clean a phone number, or raise ValueError.

    Empty/None means "no phone" and comes back as "". Otherwise only
    digits, spaces, dashes, brackets and a leading + are allowed —
    "0300-1234567" and "+92 300 1234567" are fine, letters are not.
    """
    if phone in (None, ""):
        return ""
    phone = str(phone).strip()
    if not _PHONE_RE.match(phone) or not any(c.isdigit() for c in phone):
        raise ValueError(
            "Phone number may only contain digits, spaces, dashes "
            "and a leading + (e.g. 0300-1234567).")
    return phone


def validate_gender(gender):
    """Clean a gender value, or raise ValueError.

    Empty/None means "not given" and comes back as "". Otherwise it
    must be Male, Female or Other (any case — "male" becomes "Male").
    """
    if gender in (None, ""):
        return ""
    gender = str(gender).strip().title()
    if gender not in GENDERS:
        raise ValueError("Gender must be Male, Female or Other.")
    return gender


# Step 20 (QR Patient Card): the blood groups a patient card can
# carry. Empty means "not given".
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def validate_blood_group(blood_group):
    """Clean a blood-group value, or raise ValueError.

    Empty/None means "not given" and comes back as "". Otherwise it
    must be one of A+, A-, B+, B-, AB+, AB-, O+, O- (any case —
    "o+" becomes "O+").
    """
    if blood_group in (None, ""):
        return ""
    blood_group = str(blood_group).strip().upper()
    if blood_group not in BLOOD_GROUPS:
        raise ValueError(
            "Blood group must be one of A+, A-, B+, B-, AB+, AB-,"
            " O+, O-.")
    return blood_group


def validate_patient_details(name, age, problem):
    """Check a new patient's name/age/problem, or raise ValueError.

    Used by the booking flow (CLI + API) when a patient is registered
    inline — the same rules the Add Patient form already enforces.
    Returns (name, age, problem) cleaned up.
    """
    name = str(name or "").strip()
    if not name:
        raise ValueError("Name cannot be empty.")
    problem = str(problem or "").strip()
    if not problem:
        raise ValueError("Problem cannot be empty.")
    if isinstance(age, bool) or not isinstance(age, int) \
            or not 0 <= age <= 150:
        raise ValueError("Age must be a whole number between 0 and 150.")
    return name, age, problem
# Appointments in these statuses no longer occupy their time slot —
# a new booking at the same date/time is allowed after one of these.
_INACTIVE_STATUSES = ("Cancelled", "No Show")

# Step 19 (OPD Display): the statuses that count as "waiting to be
# called" on the waiting-room screen.
WAITING_STATUSES = ("Pending", "Confirmed", "Checked In")


def _first_name(name):
    """A patient's first name only — the waiting-room screen never
    shows a full name (privacy: no full name, no phone, no age)."""
    parts = str(name or "").strip().split()
    return parts[0] if parts else "—"


def _display_order(appt):
    """Call order for the display: Emergency tokens first, then
    earliest time (no fixed time goes last), then token order."""
    return (0 if appt["emergency"] else 1,
            appt["appt_time"] or "99:99", appt["token"])


def _row_status(row):
    """An appointment heap row's status — "Pending" when the row was
    built before Step 6 (9 fields) or its stored status is empty."""
    if len(row) > 9 and row[9]:
        return row[9]
    return "Pending"


def _public_appointment(doc, row):
    """A plain dict for one heap row — the shape the API and the CLI
    both use, so the status is the same everywhere.

    Step 8 fields (11th–14th): the auto-generated Appointment ID
    (None for rows booked before Step 8), the type, the reason for
    visit and the notes. Rows built before Step 8 simply have none of
    these — the type reads as General and the rest as empty.
    """
    return {
        "token": row[2],
        "doctor_id": doc["id"],
        "doctor_name": doc["name"],
        "department": doc["spec"],
        "patient_id": row[3],
        "patient_name": row[4],
        "fee": row[5],
        "emergency": row[0] == 1,
        "booked_date": row[6] if len(row) > 6 else None,
        "appt_date": row[7] if len(row) > 7 else None,
        "appt_time": row[8] if len(row) > 8 else None,
        "status": _row_status(row),
        "apt_id": row[10] if len(row) > 10 else None,
        "appt_type": row[11] if len(row) > 11 and row[11] else "General",
        "reason": row[12] if len(row) > 12 and row[12] else "",
        "notes": row[13] if len(row) > 13 and row[13] else "",
    }

# SQLite file used by the CLI and the web server (same file, so both
# see the same patients, appointments and beds).
DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "hospital.db")


# ------------------------------------------------ Step 4: date & time
_APPT_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def validate_appt_datetime(appt_date, appt_time):
    """Check an appointment date/time and return (date, time) cleaned up.

    Date: ``YYYY-MM-DD``; empty/None means today. Time: ``HH:MM`` in
    24-hour format; empty/None means "no fixed time". Raises
    ValueError with a plain message on anything else (a wrong month,
    30 February, 25:00, 10:60, or a date written any other way).
    """
    if appt_date in (None, ""):
        date_str = datetime.date.today().isoformat()
    else:
        try:
            date_str = datetime.date.fromisoformat(str(appt_date).strip()).isoformat()
        except ValueError:
            raise ValueError(
                "Date must look like YYYY-MM-DD (e.g. 2026-11-28).")
    if appt_time in (None, ""):
        time_str = None
    else:
        time_str = str(appt_time).strip()
        if not _APPT_TIME_RE.match(time_str):
            raise ValueError(
                "Time must look like HH:MM in 24-hour format (e.g. 10:30).")
    return date_str, time_str


def _appt_when(row):
    """'2026-11-28 10:30' / '2026-11-28' / '' for a heap row.

    Rows booked before Step 4 have no appointment date/time (fields 8
    and 9 are missing or None) — they show nothing, they never crash.
    """
    appt_date = row[7] if len(row) > 7 else None
    appt_time = row[8] if len(row) > 8 else None
    if not appt_date:
        return ""
    return f"{appt_date} {appt_time}" if appt_time else appt_date


def _public_patient(pat):
    """A plain dict copy of a patient (notes as a list) — safe to hand
    out to callers and the API without exposing the internal LinkedList.
    """
    notes = []
    node = pat["notes"].head
    while node is not None:
        notes.append(node.val)
        node = node.next
    return {"id": pat["id"], "name": pat["name"], "age": pat["age"],
            "problem": pat["problem"], "visits": pat["visits"],
            "notes": notes, "registered": pat.get("registered"),
            # Step 8: Father Name, Phone and Gender (""/missing for
            # patients registered before Step 8).
            "father_name": pat.get("father_name") or "",
            "phone": pat.get("phone") or "",
            "gender": pat.get("gender") or "",
            # Step 20: Blood Group + emergency contact ("" for
            # patients registered before Step 20).
            "blood_group": pat.get("blood_group") or "",
            "emergency_contact_name":
                pat.get("emergency_contact_name") or "",
            "emergency_contact_phone":
                pat.get("emergency_contact_phone") or ""}


class Node:
    def __init__(self, val):
        self.val, self.next = val, None


class LinkedList:
    def __init__(self):
        self.head = None

    def add_last(self, val):
        node = Node(val)
        if not self.head:
            self.head = node
            return
        curr = self.head
        while curr.next:
            curr = curr.next
        curr.next = node

    def remove_last(self):
        if not self.head:
            return None
        if not self.head.next:
            val, self.head = self.head.val, None
            return val
        curr = self.head
        while curr.next.next:
            curr = curr.next
        val, curr.next = curr.next.val, None
        return val

    def show(self):
        curr, i = self.head, 1
        while curr:
            print(f"  {i}. {curr.val}")
            curr, i = curr.next, i + 1


class Stack:
    def __init__(self):
        self.top = None

    def push(self, val):
        node = Node(val)
        node.next, self.top = self.top, node

    def pop(self):
        if not self.top:
            return None
        val, self.top = self.top.val, self.top.next
        return val


class Queue:
    def __init__(self):
        self.front = self.rear = None

    def enqueue(self, val):
        node = Node(val)
        if not self.rear:
            self.front = self.rear = node
        else:
            self.rear.next = self.rear = node

    def dequeue(self):
        if not self.front:
            return None
        val, self.front = self.front.val, self.front.next
        if not self.front:
            self.rear = None
        return val

    def show(self):
        curr, i = self.front, 1
        while curr:
            print(f"  {i}. {curr.val}")
            curr, i = curr.next, i + 1


class CircularQueue:
    def __init__(self, size):
        self.size, self.items = size, [None] * size
        self.front = self.rear = self.total = 0

    def enqueue(self, item):
        if self.total == self.size:
            return False
        self.items[self.rear] = item
        self.rear = (self.rear + 1) % self.size
        self.total += 1
        return True

    def rotate(self):
        if self.total <= 1:
            return self.items[self.front] if self.total else None
        first = self.items[self.front]
        self.front = (self.front + 1) % self.size
        if self.total < self.size:
            self.items[self.rear] = first
            self.rear = (self.rear + 1) % self.size
        else:
            self.rear = self.front
        return self.items[self.front]

    def show(self):
        for i in range(self.total):
            pos = (self.front + i) % self.size
            tag = " [ON DUTY]" if i == 0 else ""
            print(f"  {i + 1}. {self.items[pos]}{tag}")


class PriorityQueue:
    def __init__(self):
        self.heap, self.count = [], 0

    def _comes_first(self, a, b):
        return (a[0], a[1]) < (b[0], b[1])

    def _move_up(self, i):
        while i > 0:
            p = (i - 1) // 2
            if self._comes_first(self.heap[i], self.heap[p]):
                self.heap[i], self.heap[p] = self.heap[p], self.heap[i]
                i = p
            else:
                break

    def _move_down(self, i):
        n = len(self.heap)
        while True:
            best, l, r = i, 2 * i + 1, 2 * i + 2
            if l < n and self._comes_first(self.heap[l], self.heap[best]):
                best = l
            if r < n and self._comes_first(self.heap[r], self.heap[best]):
                best = r
            if best == i:
                break
            self.heap[i], self.heap[best] = self.heap[best], self.heap[i]
            i = best

    def enqueue(self, is_emg, pid, name, fee, appt_date=None, appt_time=None,
                apt_id=None, appt_type=None, reason=None, notes=None,
                status="Pending"):
        self.count += 1
        token = f"{'E' if is_emg else 'N'}-{self.count}"
        # Step 3: the booking date rides along as the 7th field, so the
        # daily report can count appointments booked "today". Readers
        # that only need the first six fields are unaffected.
        # Step 4: the SCHEDULED date/time are the 8th and 9th fields.
        # Empty date means today, empty time means "no fixed time".
        # Bad values raise ValueError (see validate_appt_datetime).
        appt_date, appt_time = validate_appt_datetime(appt_date, appt_time)
        # Step 6: the status rides as the 10th field — every new
        # appointment starts Pending (or Confirmed when chosen at
        # booking, Step 8).
        # Step 8: the Appointment ID, type, reason and notes ride as
        # the 11th–14th fields. Rows built before Step 8 simply have
        # none of these (they save/load as NULL/empty).
        self.heap.append((1 if is_emg else 2, self.count, token, pid, name,
                          fee, datetime.date.today().isoformat(),
                          appt_date, appt_time, status, apt_id,
                          appt_type or "General", reason or "", notes or ""))
        self._move_up(len(self.heap) - 1)
        return token

    def remove_token(self, token):
        for i, row in enumerate(self.heap):
            if row[2] == token:
                removed = self.heap[i]
                last = self.heap.pop()
                if i < len(self.heap):
                    self.heap[i] = last
                    self._move_up(i)
                    self._move_down(i)
                return removed
        return None


def bubble_sort(items, field):
    copy = items[:]
    for i in range(len(copy)):
        for j in range(len(copy) - i - 1):
            if copy[j][field] > copy[j + 1][field]:
                copy[j], copy[j + 1] = copy[j + 1], copy[j]
    return copy


def binary_search(sorted_items, pid):
    low, high = 0, len(sorted_items) - 1
    while low <= high:
        mid = (low + high) // 2
        if sorted_items[mid]["id"] == pid:
            return sorted_items[mid]
        if sorted_items[mid]["id"] < pid:
            low = mid + 1
        else:
            high = mid - 1
    return None


class Hospital:
    NUM_BEDS = 10

    def __init__(self, db_path=None):
        # A fresh hospital starts with ZERO doctors: the old 5 starter
        # doctors were removed (Nov 2026) — staff add their own doctors
        # with add_doctor (CLI menu or web dashboard).
        self.patients_map, self.patients_list, self.doctors_map = {}, [], {}
        self.beds = [0] * self.NUM_BEDS
        self.undo_stack, self.pharmacy_q, self.shift_q = Stack(), Queue(), CircularQueue(20)
        # Step 8: the Appointment ID counter — the next number to use
        # (APT-0001, APT-0002, ...). The database load overwrites it
        # with the saved value, so IDs never repeat after a restart.
        self.apt_counter = 1
        # Persistence (Step 1): with a db file, load saved state (or
        # save this fresh empty state to the file on first run). Without
        # one, everything stays in memory as before.
        self.db_path = db_path
        self.db = Database(db_path) if db_path else None
        # Step 3: bills live in their own store (same file when a db is
        # given, pure in-memory otherwise — see billing.py).
        self.billing = Billing(db_path)
        # Step 6: status history lives in its own store (same file when
        # a db is given, pure in-memory otherwise — see
        # status_history.py). It is an audit trail: only appended to,
        # never rewritten by Database.save().
        self.status_history = StatusHistory(db_path)
        # Step 11: doctor availability, leave and holidays live in
        # their own store (same file when a db is given, pure
        # in-memory otherwise — see availability.py). Database.save()
        # never touches them.
        self.availability = Availability(db_path)
        # Step 12: in-app notifications live in their own store
        # (same file when a db is given, pure in-memory otherwise —
        # see notifications.py). Database.save() never touches them.
        self.notifications = Notifications(db_path)
        # Step 13: discharges + prescriptions live in their own
        # store (same file when a db is given, pure in-memory
        # otherwise — see discharge.py). Database.save() never
        # touches them.
        self.discharge = DischargeStore(db_path)
        # Step 14: lab tests + lab orders live in their own store
        # (same file when a db is given, pure in-memory otherwise —
        # see laboratory.py). Database.save() never touches them.
        self.lab = LabStore(db_path)
        # Step 15: OPD visits + IPD admissions live in their own
        # store (same file when a db is given, pure in-memory
        # otherwise — see opd_ipd.py). Database.save() never
        # touches them.
        self.opd_ipd = OPDIPDStore(db_path)
        # Step 16: non-doctor staff live in their own store (same
        # file when a db is given, pure in-memory otherwise — see
        # staff.py). Database.save() never touches them.
        self.staff = StaffStore(db_path)
        # Step 17: clinical record entries live in their own store
        # (same file when a db is given, pure in-memory otherwise —
        # see medical_records.py). Database.save() never touches
        # them. The history timeline itself is NOT stored anywhere —
        # patient_history() builds it by aggregating the real data.
        self.records = MedicalRecordStore(db_path)
        # Step 18: wards + which bed belongs to which ward live in
        # their own store (same file when a db is given, pure
        # in-memory otherwise — see wards.py). Database.save()
        # never touches them. On a fresh install — or a database
        # made before this step — the store seeds the five default
        # wards with beds 1-10; when it seeded, any old admission's
        # ward label is normalised to its bed's ward name when they
        # match ('Male' on a bed in Male Ward becomes 'Male Ward').
        self.wards = WardStore(db_path)
        if self.wards.seeded:
            self._migrate_admission_wards()
        if self.db is not None:
            self.db.load(self)

    def _migrate_admission_wards(self):
        """One-time Step 18 migration for databases made before
        wards existed: an old admission carried only a free-text
        ward label, so when the label names the same ward its bed
        now belongs to, rewrite it to the ward's canonical name.
        Labels that do not match any ward are left exactly as they
        are — the admission keeps working either way."""
        for adm in self.opd_ipd.list_admissions():
            bed_ward = self.wards.ward_of_bed(adm["bed_no"])
            if bed_ward is None:
                continue
            canonical = self.wards.canonical_ward_name(adm["ward"])
            if canonical is not None and canonical == bed_ward["name"] \
                    and adm["ward"] != canonical:
                self.opd_ipd.set_admission_ward(adm["id"], canonical)

    def total_beds(self):
        """How many beds the hospital has right now (wards own the
        bed list — beds added or removed change this; NUM_BEDS is
        only the fresh-install count)."""
        return self.wards.total_beds()

    def free_beds(self):
        """Bed numbers that exist and are free right now."""
        return [b for b in self.wards.bed_numbers()
                if 0 <= b - 1 < len(self.beds) and self.beds[b - 1] == 0]

    def save(self):
        """Write the current state to the database file (no-op in memory)."""
        if self.db is not None:
            self.db.save(self)

    def _persist(self):
        """Save after every change, so a restart never loses data."""
        self.save()

    def add_patient(self, pid, name, age, problem, father_name=None,
                    phone=None, gender=None, blood_group=None,
                    emergency_contact_name=None,
                    emergency_contact_phone=None, save_undo=True):
        """Register a patient.

        Step 8: Father Name, Phone and Gender are optional (empty when
        not given). A bad phone or gender raises ValueError; a
        duplicate ID just prints and adds nothing (as before — the
        test for duplicate IDs relies on it).

        Step 20: Blood Group (one of A+, A-, B+, B-, AB+, AB-, O+,
        O-) and an emergency contact name + phone are optional too.
        A bad blood group raises ValueError; the emergency phone is
        free text (any phone, or a name — it is just who to call).
        """
        if pid in self.patients_map:
            return print("  ID already exists.")
        phone = validate_phone(phone)
        gender = validate_gender(gender)
        blood_group = validate_blood_group(blood_group)
        emergency_contact_name = str(emergency_contact_name or "").strip()
        emergency_contact_phone = str(
            emergency_contact_phone or "").strip()
        # Step 3: remember the registration date for the daily report.
        pat = {"id": pid, "name": name, "age": age, "problem": problem,
               "visits": 0, "notes": LinkedList(),
               "registered": datetime.date.today().isoformat(),
               "father_name": (father_name or "").strip(),
               "phone": phone, "gender": gender,
               "blood_group": blood_group,
               "emergency_contact_name": emergency_contact_name,
               "emergency_contact_phone": emergency_contact_phone}
        self.patients_map[pid] = pat
        self.patients_list.append(pat)
        if save_undo:
            self.undo_stack.push(("ADD_PATIENT", pid))
        self._persist()
        print("  Patient added.")

    def next_patient_id(self):
        """The next free patient ID — one above the highest ID in use
        (101 when the register is empty). Used when a new patient is
        registered inside the booking flow, so nobody has to invent
        an ID number."""
        return max(self.patients_map, default=100) + 1

    def show_sorted(self, field):
        for p in bubble_sort(self.patients_list, field):
            print(f"  ID {p['id']} | {p['name']} | Age {p['age']} | {p['problem']} | Visits: {p['visits']}")

    def find_patient(self, pid):
        p = self.patients_map.get(pid)
        if not p:
            return print("  Patient not found.")
        found = binary_search(bubble_sort(self.patients_list, "id"), pid)
        print(f"  ID {p['id']} | {p['name']} | Age {p['age']} | {p['problem']} | Visits: {p['visits']} | Found: {bool(found)}")
        p["notes"].show()

    # ------------------------------------------------ Step 5: search / edit / delete
    def search_patients(self, query):
        """Find patients by ID, name or phone — one search box for all
        three (Step 8).

        * a query that is all digits matches a patient with that exact
          ID, and any patient whose phone contains those digits;
        * any other query matches patients whose NAME contains it
          (partial, case-insensitive, as before) or whose phone
          contains its digits ("0300" finds "0300-1234567").
        Returns public copies sorted by ID. An empty query matches
        nothing — it is not "show everyone" — so the caller gets an
        empty list and can say so plainly instead of dumping the whole
        register.
        """
        raw = (query or "")
        text = str(raw).strip()
        if not text:
            return []
        digits = re.sub(r"\D", "", text)
        is_id = text.isdigit()
        query_lower = text.lower()
        out = []
        for pat in sorted(self.patients_list, key=lambda p: p["id"]):
            pat_digits = re.sub(r"\D", "", pat.get("phone") or "")
            if is_id and pat["id"] == int(text):
                out.append(_public_patient(pat))
            elif query_lower in pat["name"].lower():
                out.append(_public_patient(pat))
            elif digits and pat_digits and digits in pat_digits:
                out.append(_public_patient(pat))
        return out

    def edit_patient(self, pid, name=None, age=None, problem=None,
                     father_name=None, phone=None, gender=None,
                     blood_group=None, emergency_contact_name=None,
                     emergency_contact_phone=None):
        """Change a patient's name, age and/or problem. The ID never changes.

        Only the fields you pass are changed. Raises ValueError if the
        patient does not exist or a new value is invalid (empty name /
        problem, age outside 0–150). A renamed patient's queued
        appointments show the new name too; bills keep the name they
        were made with (they are financial records). Returns the
        updated patient.

        Step 8: Father Name, Phone and Gender can be changed the same
        way (pass "" to clear one, None to leave it alone). A bad
        phone or gender raises ValueError and nothing changes.

        Step 20: Blood Group and the emergency contact name + phone
        work the same way ("" clears one, None leaves it alone). A
        bad blood group raises ValueError and nothing changes; the
        emergency phone is free text.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        if name is not None:
            name = str(name).strip()
            if not name:
                raise ValueError("Name cannot be empty.")
        if problem is not None:
            problem = str(problem).strip()
            if not problem:
                raise ValueError("Problem cannot be empty.")
        if age is not None:
            if isinstance(age, bool) or not isinstance(age, int) \
                    or not 0 <= age <= 150:
                raise ValueError(
                    "Age must be a whole number between 0 and 150.")
        if father_name is not None:
            father_name = str(father_name).strip()
        if phone is not None:
            phone = validate_phone(phone)
        if gender is not None:
            gender = validate_gender(gender)
        if blood_group is not None:
            blood_group = validate_blood_group(blood_group)
        if emergency_contact_name is not None:
            emergency_contact_name = str(
                emergency_contact_name).strip()
        if emergency_contact_phone is not None:
            emergency_contact_phone = str(
                emergency_contact_phone).strip()
        if name is not None and name != pat["name"]:
            # The name rides on the queued appointment rows too — keep
            # them in sync (heap order is untouched: priority/seq never
            # change, so the heap stays valid).
            for doc in self.doctors_map.values():
                for i, row in enumerate(doc["queue"].heap):
                    if row[3] == pid:
                        doc["queue"].heap[i] = row[:4] + (name,) + row[5:]
            pat["name"] = name
        if age is not None:
            pat["age"] = age
        if problem is not None:
            pat["problem"] = problem
        if father_name is not None:
            pat["father_name"] = father_name
        if phone is not None:
            pat["phone"] = phone
        if gender is not None:
            pat["gender"] = gender
        if blood_group is not None:
            pat["blood_group"] = blood_group
        if emergency_contact_name is not None:
            pat["emergency_contact_name"] = emergency_contact_name
        if emergency_contact_phone is not None:
            pat["emergency_contact_phone"] = emergency_contact_phone
        self._persist()
        return _public_patient(pat)

    def delete_patient(self, pid):
        """Delete a patient (Admin only — enforced by the callers).

        Removes the patient record + their notes + their queued
        appointments (their tokens leave every doctor's queue) and
        frees any bed they occupy. Bills for the patient are KEPT —
        they are financial records and keep the patient name they were
        made with. Returns a summary of what was removed. Raises
        ValueError if the patient does not exist.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        notes_count = len(_public_patient(pat)["notes"])
        removed_tokens = []
        for doc in self.doctors_map.values():
            tokens = [row[2] for row in doc["queue"].heap if row[3] == pid]
            for token in tokens:
                doc["queue"].remove_token(token)
                removed_tokens.append(f"{doc['id']} {token}")
        freed_beds = [i + 1 for i, b in enumerate(self.beds) if b == pid]
        for bed_no in freed_beds:
            self.beds[bed_no - 1] = 0
        # Step 15: close any open IPD admission, so no admission is
        # left open for a patient who no longer exists.
        self.opd_ipd.close_admission_for_patient(pid)
        self.patients_map.pop(pid)
        self.patients_list = [p for p in self.patients_list
                              if p["id"] != pid]
        self._persist()
        return {"id": pid, "name": pat["name"],
                "notes_removed": notes_count,
                "appointments_removed": removed_tokens,
                "beds_freed": freed_beds}

    # ------------------------------------------------ Step 20: QR patient card
    def patient_qr_card(self, pid, origin=DEFAULT_ORIGIN, role="Admin",
                        user_doctor_id=None):
        """The printable QR card for a patient: the card details
        (name, ID, age, gender, blood group, emergency contact), the
        QR payload URL and the QR code itself as an SVG string.

        The payload is ``{origin}/patient/<id>`` — it carries NO
        medical data, only the patient ID and the server address, so
        scanning it just opens that patient's record (after login).
        Raises ValueError for an unknown patient, and
        PermissionError when a Doctor linked to one doctor asks for
        a patient who has had no care under that doctor (the same
        "own patient" rule as Medical Records).
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        if role == "Doctor" and user_doctor_id is not None and not \
                self._patient_has_care_with(pid, user_doctor_id):
            raise PermissionError(
                "Doctors can only view their own patients' QR cards.")
        public = _public_patient(pat)
        payload = patient_card_url(origin, pid)
        card = {
            "id": public["id"],
            "name": public["name"],
            "age": public["age"],
            "gender": public["gender"],
            "blood_group": public["blood_group"],
            "emergency_contact_name":
                public["emergency_contact_name"],
            "emergency_contact_phone":
                public["emergency_contact_phone"],
            "payload": payload,
        }
        return {"card": card, "payload": payload,
                "qr_svg": encode_qr(payload).svg()}

    def patient_qr_card_html(self, pid, origin=DEFAULT_ORIGIN,
                             role="Admin", user_doctor_id=None):
        """The same card as a standalone printable HTML page (inline
        CSS + the QR as inline SVG — no external files), for the
        CLI's card file. Returns (filename, html)."""
        result = self.patient_qr_card(
            pid, origin=origin, role=role,
            user_doctor_id=user_doctor_id)
        return (f"patient-card-{pid}.html",
                patient_card_html(result["card"], result["qr_svg"]))

    # ------------------------------------------------ Step 13: discharge + prescriptions
    def patient_bed(self, pid):
        """The 1-based bed number a patient occupies, or None."""
        for i, b in enumerate(self.beds):
            if b == pid:
                return i + 1
        return None

    def _patient_has_appointment_with(self, pid, doctor_id):
        """True when the patient has ANY appointment row in this
        doctor's queue (any status) — the "own patient" test for a
        Doctor user (see discharge_patient / create_prescription)."""
        doc = self.doctors_map.get(str(doctor_id or "").upper())
        if not doc:
            return False
        return any(row[3] == pid for row in doc["queue"].heap)

    def unpaid_bills_for_patient(self, pid):
        """Unpaid bills for one patient — {"count", "total"} (Rs).

        Used for the discharge warning: unpaid bills never block a
        discharge, they are only shown so the staff can see them.
        """
        unpaid = self.billing.list_bills(patient_id=pid, status="Unpaid")
        return {"count": len(unpaid),
                "total": sum(b["total"] for b in unpaid)}

    def discharge_patient(self, pid, reason="", notes="",
                          discharged_by="system", role="Admin",
                          user_doctor_id=None):
        """Discharge a patient.

        Frees their bed at once (when they occupy one) and records
        the discharge — date/time, bed, reason, notes, who did it —
        in the discharges table, so it survives a restart. A patient
        with no bed is discharged from care the same way (bed None,
        nothing to free). The patient keeps their record, notes,
        appointments, bills and prescriptions; only the bed is freed
        and nothing else is removed — their active queue entries stay
        exactly as they are.

        Roles: Admin discharges anyone; a Doctor only discharges
        their OWN patients (an appointment under their linked doctor
        — a Doctor with no link may discharge anyone, the same rule
        as appointment statuses); a Receptionist may not discharge
        at all (PermissionError). Raises ValueError if the patient
        does not exist.

        Returns {"discharge", "bed_freed", "admission_closed",
        "unpaid_bills", "unpaid_total"} — the unpaid figures are a
        WARNING only, they never block the discharge.
        Step 15: when the patient is currently admitted (IPD), the
        discharge also closes that admission (with this discharge's
        id on it) — "admission_closed" is the admission id, or None.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        if role == "Doctor":
            if user_doctor_id is not None and not \
                    self._patient_has_appointment_with(pid, user_doctor_id):
                raise PermissionError(
                    "Doctors can only discharge their own patients.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot discharge patients.")
        bed_no = self.patient_bed(pid)
        if bed_no is not None:
            self.beds[bed_no - 1] = 0
        record = self.discharge.record_discharge(
            pid, pat["name"], bed_no, reason, notes, discharged_by)
        # Step 15: discharging an admitted patient closes their IPD
        # admission too (with this discharge's id on it) — the bed
        # is already freed above. A patient with no admission gets
        # nothing closed.
        admission = self.opd_ipd.close_admission_for_patient(
            pid, discharge_id=record["id"])
        self._persist()
        unpaid = self.unpaid_bills_for_patient(pid)
        return {"discharge": record, "bed_freed": bed_no,
                "admission_closed": admission["id"]
                if admission is not None else None,
                "unpaid_bills": unpaid["count"],
                "unpaid_total": unpaid["total"]}

    def discharge_history(self, pid):
        """All discharges for one patient, NEWEST first.

        Raises ValueError if the patient does not exist.
        """
        if pid not in self.patients_map:
            raise ValueError("Patient not found.")
        return self.discharge.discharge_history(pid)

    def patient_discharge_status(self, pid):
        """Discharge state for the patient page + the "Discharged"
        marker in the patient list.

        {"discharged": bool, "latest": record or None, "bed_no":
        current bed or None, "unpaid_bills", "unpaid_total"}. A
        patient counts as discharged when their LATEST event is a
        discharge and they occupy no bed right now — assigning them
        a bed again (a re-admission) clears the marker, even though
        the discharge history stays on record. Unknown patients
        report not discharged with no history.
        """
        if pid not in self.patients_map:
            return {"discharged": False, "latest": None, "bed_no": None,
                    "unpaid_bills": 0, "unpaid_total": 0}
        latest = self.discharge.latest_discharge(pid)
        bed_no = self.patient_bed(pid)
        unpaid = self.unpaid_bills_for_patient(pid)
        return {"discharged": latest is not None and bed_no is None,
                "latest": latest, "bed_no": bed_no,
                "unpaid_bills": unpaid["count"],
                "unpaid_total": unpaid["total"]}

    def create_prescription(self, pid, doctor_id, items, apt_id=None,
                            prescribed_by=None, role="Admin",
                            user_doctor_id=None):
        """A doctor writes a prescription for a patient.

        ``items`` is a list of medicine dicts (medicine, dose,
        timing, duration, optional notes) — at least one is
        required. The prescription is linked to the patient, the
        prescribing doctor and, when given, one appointment (its APT
        ID — "D1:N-1" works for rows booked before Step 8, like the
        details page). Returns the stored prescription with items.

        Roles: Admin prescribes for any patient under any doctor; a
        Doctor only prescribes for their OWN patients (an appointment
        under their linked doctor — and the prescription must be
        under that same doctor; a Doctor with no link may prescribe
        under any doctor); a Receptionist may not prescribe at all
        (PermissionError). Raises ValueError for an unknown patient
        / doctor / appointment or a bad medicine item.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        doctor_id = str(doctor_id or "").strip().upper()
        doc = self.doctors_map.get(doctor_id)
        if not doc:
            raise ValueError("Doctor not found.")
        if apt_id:
            apt_doc, appt = self.get_appointment_by_id(apt_id)
            if apt_doc is None or appt is None:
                raise ValueError("Appointment not found.")
            if appt["patient_id"] != pid:
                raise ValueError(
                    "That appointment belongs to another patient.")
        if role == "Doctor":
            if user_doctor_id is not None \
                    and user_doctor_id.upper() != doctor_id:
                raise PermissionError(
                    "Doctors can only write prescriptions as their own doctor.")
            if user_doctor_id is not None and not \
                    self._patient_has_appointment_with(pid, doctor_id):
                raise PermissionError(
                    "Doctors can only write prescriptions for their own patients.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot write prescriptions.")
        return self.discharge.create_prescription(
            pid, pat["name"], doc["id"], doc["name"], items,
            apt_id=(str(apt_id).strip() if apt_id else None),
            prescribed_by=prescribed_by)

    def get_prescription(self, prescription_id):
        """One prescription with its items, or None."""
        return self.discharge.get_prescription(prescription_id)

    def list_prescriptions(self, patient_id=None, doctor_id=None,
                           role="Admin", user_doctor_id=None):
        """Prescriptions, optionally filtered by patient / doctor.

        A Doctor linked to one doctor only ever sees that doctor's
        prescriptions, whatever they ask for (the same rule as
        appointment lists). Unknown patients / doctors give an empty
        list, not an error — the caller asked for a filter, not a
        record.
        """
        if role == "Doctor" and user_doctor_id is not None:
            doctor_id = user_doctor_id.upper()
        if doctor_id is not None:
            doctor_id = str(doctor_id).strip().upper()
        return self.discharge.list_prescriptions(
            patient_id=patient_id, doctor_id=doctor_id)

    def dispense_prescription(self, prescription_id, dispensed_by="system",
                              role="Admin", positions=None):
        """Dispense a prescription at the pharmacy.

        ``positions`` is a list of 0-based item positions to dispense
        (None = every item not dispensed yet). When every item is
        dispensed the prescription becomes ``Dispensed`` (with
        who/when); a partial dispense leaves it ``Active`` with the
        dispensed items marked. Admin and Receptionist may dispense;
        a Doctor may not (PermissionError). Raises ValueError if the
        prescription does not exist, is already fully dispensed, or
        a position is invalid / already dispensed. Returns the
        updated prescription.
        """
        if role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot dispense prescriptions.")
        return self.discharge.dispense_prescription(
            prescription_id, dispensed_by, positions=positions)

    # ------------------------------------------------ Step 14: laboratory
    def add_lab_test(self, name, category="Other", price=0,
                     normal_range="", notes="", role="Admin"):
        """Add one test to the lab catalogue. Admin only
        (PermissionError otherwise). Raises ValueError for a bad
        name, category or price. Returns the stored test."""
        if role != "Admin":
            raise PermissionError(
                "Only Admin can manage the lab test catalogue.")
        return self.lab.add_test(name, category, price,
                                 normal_range, notes)

    def edit_lab_test(self, test_id, name=None, category=None,
                      price=None, normal_range=None, notes=None,
                      role="Admin"):
        """Change a catalogue test — only the fields you pass change.
        Admin only. Orders already made keep the price and normal
        range they were ordered with. Raises ValueError if the test
        does not exist or a new value is invalid. Returns the
        updated test."""
        if role != "Admin":
            raise PermissionError(
                "Only Admin can manage the lab test catalogue.")
        return self.lab.edit_test(test_id, name, category, price,
                                  normal_range, notes)

    def delete_lab_test(self, test_id, role="Admin"):
        """Remove a catalogue test. Admin only; refused with a plain
        message when any order already references the test (those
        orders are history). Returns True."""
        if role != "Admin":
            raise PermissionError(
                "Only Admin can manage the lab test catalogue.")
        return self.lab.delete_test(test_id)

    def list_lab_tests(self, category=None):
        """All catalogue tests in id order, optionally one category.
        Every role may read the catalogue."""
        return self.lab.list_tests(category=category)

    def get_lab_test(self, test_id):
        """One catalogue test, or None."""
        return self.lab.get_test(test_id)

    def order_lab_tests(self, pid, test_ids, doctor_id, apt_id=None,
                        ordered_by="system", role="Admin",
                        user_doctor_id=None):
        """Order one or more lab tests for a patient — one order per
        test, each copying the test's name, category, price and
        normal range at order time.

        Roles: Admin orders for any patient under any doctor; a
        Doctor only orders for their OWN patients (an appointment
        under their linked doctor — and the order must be under
        that same doctor; a Doctor with no link may order under any
        doctor); a Receptionist may not order at all
        (PermissionError). Raises ValueError for an unknown patient
        / doctor / appointment / test. Returns the created orders.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        doctor_id = str(doctor_id or "").strip().upper()
        doc = self.doctors_map.get(doctor_id)
        if not doc:
            raise ValueError("Doctor not found.")
        if apt_id:
            apt_doc, appt = self.get_appointment_by_id(apt_id)
            if apt_doc is None or appt is None:
                raise ValueError("Appointment not found.")
            if appt["patient_id"] != pid:
                raise ValueError(
                    "That appointment belongs to another patient.")
        if role == "Doctor":
            if user_doctor_id is not None \
                    and user_doctor_id.upper() != doctor_id:
                raise PermissionError(
                    "Doctors can only order lab tests as their own doctor.")
            if user_doctor_id is not None and not \
                    self._patient_has_appointment_with(pid, doctor_id):
                raise PermissionError(
                    "Doctors can only order lab tests for their own patients.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot order lab tests.")
        return self.lab.order_tests(
            pid, pat["name"], doc["id"], doc["name"], test_ids,
            apt_id=(str(apt_id).strip() if apt_id else None),
            ordered_by=ordered_by)

    def get_lab_order(self, order_id):
        """One lab order, or None."""
        return self.lab.get_order(order_id)

    def list_lab_orders(self, patient_id=None, doctor_id=None,
                        status=None, q=None, role="Admin",
                        user_doctor_id=None):
        """Lab orders, newest first, optionally filtered by patient /
        doctor / status / a search string (patient or test name).

        A Doctor linked to one doctor only ever sees that doctor's
        orders, whatever they ask for (the same rule as appointment
        lists and prescriptions). Unknown patients / doctors give an
        empty list, not an error — the caller asked for a filter,
        not a record.
        """
        if role == "Doctor" and user_doctor_id is not None:
            doctor_id = user_doctor_id.upper()
        if doctor_id is not None:
            doctor_id = str(doctor_id).strip().upper()
        orders = self.lab.list_orders(
            patient_id=patient_id, doctor_id=doctor_id, status=status)
        if q:
            needle = str(q).strip().lower()
            if needle:
                orders = [o for o in orders
                          if needle in (o["patient_name"] or "").lower()
                          or needle in (o["test_name"] or "").lower()]
        return list(reversed(orders))

    def collect_lab_order(self, order_id, collected_by="system",
                          role="Admin"):
        """Mark the sample collected (Ordered -> Sample Collected).
        Admin and Receptionist (the lab desk) may collect; a Doctor
        may not (PermissionError). Raises ValueError if the order
        does not exist or is not waiting for collection. Returns the
        updated order."""
        if role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot collect lab samples.")
        return self.lab.collect_order(order_id, collected_by)

    def enter_lab_result(self, order_id, value, unit="", remarks="",
                         result_by="system", role="Admin",
                         user_doctor_id=None):
        """Enter a result (Sample Collected -> Completed).

        The value is kept as text; when it is numeric and the normal
        range frozen into the order is numeric too, the result is
        flagged Normal / High / Low. Roles: Admin may enter any
        result; a Doctor only the results of orders under their OWN
        linked doctor (a Doctor with no link may enter any result);
        a Receptionist may not enter results at all
        (PermissionError). Raises ValueError if the order does not
        exist, is not waiting for a result, or the value is empty.
        A Completed order cannot be edited again. Returns the
        updated order.
        """
        order = self.lab.get_order(order_id)
        if role == "Doctor":
            if user_doctor_id is not None and order is not None \
                    and user_doctor_id.upper() != order["doctor_id"]:
                raise PermissionError(
                    "Doctors can only enter results for their own"
                    " lab orders.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot enter lab results.")
        return self.lab.enter_result(order_id, value, unit, remarks,
                                     result_by)

    def cancel_lab_order(self, order_id, cancelled_by="system",
                         role="Admin", user_doctor_id=None):
        """Cancel a lab order (Ordered or Sample Collected ->
        Cancelled). Roles: Admin may cancel any order; a Doctor only
        orders under their OWN linked doctor (a Doctor with no link
        may cancel any order); a Receptionist may not cancel at all
        (PermissionError). A Completed order can never be cancelled.
        Returns the updated order."""
        order = self.lab.get_order(order_id)
        if role == "Doctor":
            if user_doctor_id is not None and order is not None \
                    and user_doctor_id.upper() != order["doctor_id"]:
                raise PermissionError(
                    "Doctors can only cancel their own lab orders.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot cancel lab orders.")
        return self.lab.cancel_order(order_id, cancelled_by)

    def lab_summary(self, start, end, doctor_id=None, department=None):
        """Lab figures for a date range (YYYY-MM-DD, inclusive):
        orders by their current status (ordered / collected /
        completed / cancelled) and lab revenue — the prices of
        Completed orders in the range. ``doctor_id`` / ``department``
        narrow it the same way the appointment report does; a
        Doctor user passes their own doctor_id (the server enforces
        it)."""
        start = str(start)
        end = str(end)
        if doctor_id:
            doctor_id = str(doctor_id).strip().upper()
        if department:
            department = str(department).strip()
        ordered = collected = completed = cancelled = 0
        revenue = 0
        for order in self.lab.list_orders():
            if not (start <= order["date"] <= end):
                continue
            if doctor_id and order["doctor_id"] != doctor_id:
                continue
            if department:
                doc = self.doctors_map.get(order["doctor_id"])
                if doc is None or doc["spec"] != department:
                    continue
            if order["status"] == "Ordered":
                ordered += 1
            elif order["status"] == "Sample Collected":
                collected += 1
            elif order["status"] == "Completed":
                completed += 1
                revenue += order["price"]
            elif order["status"] == "Cancelled":
                cancelled += 1
        return {"ordered": ordered, "collected": collected,
                "completed": completed, "cancelled": cancelled,
                "revenue": revenue}

    # ------------------------------------------------ Step 15: OPD / IPD
    def register_opd_visit(self, pid, doctor_id, reason, apt_id=None,
                           appt_date=None, appt_time=None,
                           created_by="system", role="Admin",
                           user_doctor_id=None):
        """Register a walk-in OPD visit — no bed, no appointment
        needed (though it CAN be linked to an appointment by APT ID
        when it comes from one).

        The visit starts Waiting; the consultation fee is the
        doctor's fee, frozen here so later fee changes never
        rewrite it. The date defaults to today and the time is
        optional (HH:MM, 24-hour — validated like appointments).

        Roles: Admin and Receptionist register for anyone; a Doctor
        only registers their OWN patients (an appointment under
        their linked doctor — and the visit must be under that same
        doctor; a Doctor with no link may register under any
        doctor). Raises ValueError for an unknown patient / doctor /
        appointment, a bad date/time or an empty reason. Returns
        the stored visit.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        doctor_id = str(doctor_id or "").strip().upper()
        doc = self.doctors_map.get(doctor_id)
        if not doc:
            raise ValueError("Doctor not found.")
        if apt_id:
            apt_doc, appt = self.get_appointment_by_id(apt_id)
            if apt_doc is None or appt is None:
                raise ValueError("Appointment not found.")
            if appt["patient_id"] != pid:
                raise ValueError(
                    "That appointment belongs to another patient.")
        date_str, time_str = validate_appt_datetime(appt_date, appt_time)
        if role == "Doctor":
            if user_doctor_id is not None \
                    and user_doctor_id.upper() != doctor_id:
                raise PermissionError(
                    "Doctors can only register OPD visits as their own doctor.")
            if user_doctor_id is not None and not \
                    self._patient_has_appointment_with(pid, doctor_id):
                raise PermissionError(
                    "Doctors can only register OPD visits for their own patients.")
        elif role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot register OPD visits.")
        return self.opd_ipd.register_visit(
            pid, pat["name"], doc["id"], doc["name"], reason,
            apt_id=(str(apt_id).strip() if apt_id else None),
            date=date_str, time=time_str, fee=doc["fee"],
            created_by=created_by)

    def get_opd_visit(self, visit_id):
        """One OPD visit, or None."""
        return self.opd_ipd.get_visit(visit_id)

    def list_opd_visits(self, patient_id=None, doctor_id=None,
                        status=None, date=None, q=None, role="Admin",
                        user_doctor_id=None):
        """OPD visits, newest first, optionally filtered by patient /
        doctor / status / date / a search string (patient name or
        reason).

        A Doctor linked to one doctor only ever sees that doctor's
        visits, whatever they ask for (the same rule as appointment
        lists, prescriptions and lab orders). Unknown patients /
        doctors give an empty list, not an error — the caller asked
        for a filter, not a record.
        """
        if role == "Doctor" and user_doctor_id is not None:
            doctor_id = user_doctor_id.upper()
        if doctor_id is not None:
            doctor_id = str(doctor_id).strip().upper()
        visits = self.opd_ipd.list_visits(
            patient_id=patient_id, doctor_id=doctor_id, status=status,
            date=date)
        if q:
            needle = str(q).strip().lower()
            if needle:
                visits = [v for v in visits
                          if needle in (v["patient_name"] or "").lower()
                          or needle in (v["reason"] or "").lower()]
        return list(reversed(visits))

    def _opd_visit_for_doctor(self, visit_id, role, user_doctor_id):
        """The visit, after the Doctor-owns-it check — a Doctor
        linked to one doctor may only touch visits under that
        doctor (a Doctor with no link may touch any visit).
        Returns None when the visit does not exist (the caller
        reports 404). Raises PermissionError otherwise."""
        visit = self.opd_ipd.get_visit(visit_id)
        if role == "Doctor" and visit is not None \
                and user_doctor_id is not None \
                and user_doctor_id.upper() != visit["doctor_id"]:
            raise PermissionError(
                "Doctors can only change their own OPD visits.")
        return visit

    def start_opd_visit(self, visit_id, started_by="system",
                        role="Admin", user_doctor_id=None):
        """Start the consultation (Waiting -> In Consultation).
        Admin or the visit's own Doctor; a Receptionist may not
        (PermissionError). Raises ValueError if the visit does not
        exist or is not waiting. Returns the updated visit."""
        visit = self._opd_visit_for_doctor(visit_id, role,
                                           user_doctor_id)
        if visit is None:
            raise ValueError("OPD visit not found.")
        if role not in ("Admin", "Doctor"):
            raise PermissionError(
                f"Role {role} cannot start OPD consultations.")
        return self.opd_ipd.start_visit(visit_id, started_by)

    def complete_opd_visit(self, visit_id, completed_by="system",
                           role="Admin", user_doctor_id=None):
        """Finish the consultation (In Consultation -> Completed).
        Admin or the visit's own Doctor; a Receptionist may not
        (PermissionError). Raises ValueError if the visit does not
        exist or is not in consultation. Returns the updated visit."""
        visit = self._opd_visit_for_doctor(visit_id, role,
                                           user_doctor_id)
        if visit is None:
            raise ValueError("OPD visit not found.")
        if role not in ("Admin", "Doctor"):
            raise PermissionError(
                f"Role {role} cannot complete OPD consultations.")
        return self.opd_ipd.complete_visit(visit_id, completed_by)

    def cancel_opd_visit(self, visit_id, cancelled_by="system",
                         role="Admin", user_doctor_id=None):
        """Cancel a visit (Waiting or In Consultation -> Cancelled).
        Admin, Receptionist, or the visit's own Doctor. A Completed
        visit can never be cancelled. Raises ValueError if the visit
        does not exist or cannot be cancelled. Returns the updated
        visit."""
        visit = self._opd_visit_for_doctor(visit_id, role,
                                           user_doctor_id)
        if visit is None:
            raise ValueError("OPD visit not found.")
        if role not in ("Admin", "Doctor", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot cancel OPD visits.")
        return self.opd_ipd.cancel_visit(visit_id, cancelled_by)

    def generate_opd_bill(self, visit_id, role="Admin"):
        """Bill a Completed OPD visit — the first line is the
        consultation fee frozen into the visit. The bill token is
        ``OPD-<visit id>``, so the one-bill-per-token rule refuses
        a second bill for the same visit with a plain message.

        Admin and Receptionist may bill (the same roles as
        create_bill); a Doctor may not (PermissionError). Raises
        ValueError if the visit does not exist, is not Completed,
        or was already billed. Returns the bill."""
        if role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot bill OPD visits.")
        visit = self.opd_ipd.get_visit(visit_id)
        if visit is None:
            raise ValueError("OPD visit not found.")
        if visit["status"] != "Completed":
            raise ValueError(
                "Only a Completed OPD visit can be billed — this one"
                f" is {visit['status']}.")
        if visit.get("bill_id") is not None:
            raise ValueError(
                "This OPD visit has already been billed"
                f" (bill #{visit['bill_id']}).")
        bill = self.billing.create_bill(
            visit["patient_id"], visit["patient_name"],
            visit["doctor_id"], visit["doctor_name"],
            f"OPD-{visit['id']}", visit["fee"])
        self.opd_ipd.set_visit_bill(visit_id, bill["id"])
        return bill

    def _ensure_bed_slot(self, bed_no):
        """Grow the occupancy list so bed ``bed_no`` has a slot
        (beds added after the hospital started need one; removed
        beds keep their slot as a dead 0, never counted)."""
        while len(self.beds) < bed_no:
            self.beds.append(0)

    def admit_patient(self, pid, doctor_id, bed_no, ward="General",
                      reason="", admitted_by="system", role="Admin",
                      user_doctor_id=None, ward_id=None):
        """Admit a patient to a bed (IPD).

        The bed must exist and be free — an occupied bed is
        refused with a plain message naming the patient in it —
        and the patient must not already be admitted. The
        admission occupies the bed at once (the same ``self.beds``
        the bed menu and the discharge flow use, so it survives a
        restart through the database).

        Step 18: admissions are ward-first — pass ``ward_id`` and
        the bed must belong to that ward (otherwise ValueError
        naming the ward the bed is actually in), and the
        admission's ward label becomes that ward's name. Without
        ``ward_id`` the ``ward`` label is kept exactly as passed
        (blank means General), as before — old callers and old
        data keep working.

        Roles: admitting is bed management — Admin and Receptionist
        only; a Doctor may not admit (PermissionError). Raises
        ValueError for an unknown patient / doctor, a bed that does
        not exist, an occupied bed or a patient already admitted.
        Returns the stored admission.
        """
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        doctor_id = str(doctor_id or "").strip().upper()
        doc = self.doctors_map.get(doctor_id)
        if not doc:
            raise ValueError("Doctor not found.")
        if role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot admit patients.")
        try:
            bed_no = int(bed_no)
        except (TypeError, ValueError):
            raise ValueError("Bed number must be a whole number.")
        if self.wards.ward_id_of_bed(bed_no) is None:
            raise ValueError(f"Bed {bed_no} does not exist.")
        if ward_id is not None:
            try:
                ward_id = int(ward_id)
            except (TypeError, ValueError):
                raise ValueError("Ward ID must be a number.")
            target = self.wards.get_ward(ward_id)
            if target is None:
                raise ValueError("Ward not found.")
            if self.wards.ward_id_of_bed(bed_no) != ward_id:
                actual = self.wards.ward_of_bed(bed_no)
                raise ValueError(
                    f"Bed {bed_no} is in "
                    f"{actual['name'] if actual else 'no ward'},"
                    f" not {target['name']}.")
            ward = target["name"]
        occupant = self.beds[bed_no - 1] \
            if bed_no - 1 < len(self.beds) else 0
        if occupant != 0:
            other = self.patients_map.get(occupant)
            name = other["name"] if other else f"patient #{occupant}"
            raise ValueError(
                f"Bed {bed_no} is already occupied by {name}.")
        if self.opd_ipd.active_admission_for_patient(pid) is not None:
            raise ValueError(
                f"{pat['name']} is already admitted.")
        self._ensure_bed_slot(bed_no)
        self.beds[bed_no - 1] = pid
        try:
            adm = self.opd_ipd.admit(
                pid, pat["name"], doc["id"], doc["name"], bed_no,
                ward=ward, reason=reason, admitted_by=admitted_by)
        except Exception:
            self.beds[bed_no - 1] = 0
            raise
        self._persist()
        return adm

    def get_ipd_admission(self, admission_id):
        """One IPD admission, or None."""
        return self.opd_ipd.get_admission(admission_id)

    def list_ipd_admissions(self, patient_id=None, doctor_id=None,
                            status=None, q=None, role="Admin",
                            user_doctor_id=None):
        """IPD admissions, newest first, optionally filtered by
        patient / doctor / status / a search string (patient name
        or ward).

        A Doctor linked to one doctor only ever sees that doctor's
        admissions, whatever they ask for. Unknown patients /
        doctors give an empty list, not an error.
        """
        if role == "Doctor" and user_doctor_id is not None:
            doctor_id = user_doctor_id.upper()
        if doctor_id is not None:
            doctor_id = str(doctor_id).strip().upper()
        rows = self.opd_ipd.list_admissions(
            patient_id=patient_id, doctor_id=doctor_id, status=status)
        if q:
            needle = str(q).strip().lower()
            if needle:
                rows = [a for a in rows
                        if needle in (a["patient_name"] or "").lower()
                        or needle in (a["ward"] or "").lower()]
        return list(reversed(rows))

    def bed_occupancy(self):
        """Every bed that exists right now: number, who occupies it
        (patient id + name or None), the ward label and admission id
        when the occupant is here through an IPD admission, and
        whether it is free — plus the bed's ward (``ward_id`` /
        ``ward_name``), which is what the wards grouping uses.
        Beds assigned through the bed menu (without an admission)
        show their occupant with ward "—" and no admission, but
        their ``ward_name`` is still the bed's real ward. Removed
        beds are not listed at all.
        """
        out = []
        for bed_no in self.wards.bed_numbers():
            pid = self.beds[bed_no - 1] \
                if 0 <= bed_no - 1 < len(self.beds) else 0
            adm = None
            if pid != 0:
                adm = self.opd_ipd.active_admission_for_patient(pid)
            pat = self.patients_map.get(pid) if pid != 0 else None
            bed_ward = self.wards.ward_of_bed(bed_no)
            out.append({
                "bed_no": bed_no,
                "patient_id": pid if pid != 0 else None,
                "patient_name": pat["name"] if pat else None,
                "ward": adm["ward"] if adm else "—",
                "ward_id": bed_ward["id"] if bed_ward else None,
                "ward_name": bed_ward["name"] if bed_ward else "—",
                "admission_id": adm["id"] if adm else None,
                "free": pid == 0,
            })
        return out

    def wards_with_occupancy(self):
        """Every ward with its beds (bed number + occupant + free)
        and its occupancy figures — the shape the Wards view and
        GET /api/ipd/beds group by."""
        occupancy = {b["bed_no"]: b for b in self.bed_occupancy()}
        out = []
        for ward in self.wards.list_wards():
            beds = [occupancy[n] for n in ward["beds"]
                    if n in occupancy]
            occupied = sum(1 for b in beds if not b["free"])
            total = len(beds)
            out.append({
                "id": ward["id"],
                "name": ward["name"],
                "notes": ward["notes"],
                "created_by": ward["created_by"],
                "created_at": ward["created_at"],
                "beds": beds,
                "bed_count": total,
                "occupied": occupied,
                "free": total - occupied,
                "occupancy_pct": round(100 * occupied / total, 1)
                if total else 0,
            })
        return out

    def opd_ipd_summary(self, start, end, doctor_id=None,
                        department=None):
        """OPD / IPD figures for a date range (YYYY-MM-DD,
        inclusive): OPD visits in the range by their current status
        (waiting / in consultation / completed / cancelled), current
        admissions right now, and bed occupancy (occupied / total /
        percent). ``doctor_id`` / ``department`` narrow the visit
        counts the same way the appointment report does; a Doctor
        user passes their own doctor_id (the server enforces it).
        Admissions and beds are hospital-wide — they are never
        narrowed by doctor."""
        start = str(start)
        end = str(end)
        if doctor_id:
            doctor_id = str(doctor_id).strip().upper()
        if department:
            department = str(department).strip()
        waiting = in_consult = completed = cancelled = 0
        for visit in self.opd_ipd.list_visits():
            if not (start <= visit["date"] <= end):
                continue
            if doctor_id and visit["doctor_id"] != doctor_id:
                continue
            if department:
                doc = self.doctors_map.get(visit["doctor_id"])
                if doc is None or doc["spec"] != department:
                    continue
            if visit["status"] == "Waiting":
                waiting += 1
            elif visit["status"] == "In Consultation":
                in_consult += 1
            elif visit["status"] == "Completed":
                completed += 1
            elif visit["status"] == "Cancelled":
                cancelled += 1
        total = self.total_beds()
        occupied = sum(1 for b in self.bed_occupancy() if not b["free"])
        return {
            "opd_waiting": waiting,
            "opd_in_consultation": in_consult,
            "opd_completed": completed,
            "opd_cancelled": cancelled,
            "opd_total": waiting + in_consult + completed + cancelled,
            "admissions_current": len(
                self.opd_ipd.list_admissions(status="Admitted")),
            "beds_occupied": occupied,
            "beds_total": total,
            "bed_occupancy_pct": round(100 * occupied / total, 1)
            if total else 0,
            # Step 18: the same occupancy broken down per ward.
            "wards": [{
                "id": w["id"], "name": w["name"],
                "total": w["bed_count"], "occupied": w["occupied"],
                "free": w["free"],
                "occupancy_pct": w["occupancy_pct"],
            } for w in self.wards_with_occupancy()],
        }

    # ------------------------------------------------ Step 16: Staff
    def add_staff(self, name, role, phone="", shift="Morning",
                  department="", joining_date=None, salary=0, notes="",
                  created_by="system", user_role="Admin"):
        """Add a non-doctor staff member (Nurse, Receptionist,
        Pharmacist, Lab Technician, Ward Boy, Accountant, Cleaner,
        Security, Other).

        Admin only (PermissionError otherwise — a Doctor or
        Receptionist may only VIEW staff). Raises ValueError for an
        empty name, a bad role / shift / joining date or a negative
        salary. Returns the stored record."""
        if user_role != "Admin":
            raise PermissionError(
                "Only Admin can manage staff.")
        return self.staff.add_staff(
            name, role, phone=phone, shift=shift, department=department,
            joining_date=joining_date, salary=salary, notes=notes,
            created_by=created_by)

    def get_staff(self, staff_id):
        """One staff record, or None."""
        return self.staff.get_staff(staff_id)

    def list_staff(self, role=None, shift=None, status=None,
                   department=None, q=None):
        """Staff, newest first, optionally filtered by role / shift
        / status / department and a search string (part of the name
        or the notes). Every role may read the list."""
        return list(reversed(self.staff.list_staff(
            role=role, shift=shift, status=status, department=department,
            q=q)))

    def update_staff(self, staff_id, user_role="Admin", **fields):
        """Edit a staff record — only the given fields change, the
        ID never changes. Admin only (PermissionError otherwise).
        Raises ValueError for an unknown staff member or a bad
        value. Returns the updated record."""
        if user_role != "Admin":
            raise PermissionError(
                "Only Admin can manage staff.")
        return self.staff.update_staff(staff_id, **fields)

    def set_staff_status(self, staff_id, status, user_role="Admin"):
        """Change a staff member's status (Active / On Leave /
        Left). Admin only. Returns the updated record."""
        if user_role != "Admin":
            raise PermissionError(
                "Only Admin can manage staff.")
        return self.staff.set_status(staff_id, status)

    def delete_staff(self, staff_id, user_role="Admin"):
        """Delete a staff record — only that record goes away; it
        never touches patients, doctors, appointments or bills.
        Admin only (PermissionError otherwise). Returns the deleted
        record, or None when there is no such staff member."""
        if user_role != "Admin":
            raise PermissionError(
                "Only Admin can manage staff.")
        return self.staff.delete_staff(staff_id)

    def staff_summary(self):
        """Staff figures: total, active, on leave, left, and a
        per-role count. Hospital-wide — never narrowed by doctor
        or department."""
        return self.staff.summary()

    # ------------------------------------------------ Step 17: Medical Records
    HISTORY_KINDS = ("appointment", "opd_visit", "ipd_admission",
                     "lab_order", "prescription", "discharge", "bill",
                     "note", "medical_record")

    def _patient_has_care_with(self, pid, doctor_id):
        """True when the patient has had care under this doctor: any
        appointment row, OPD visit, IPD admission or lab order under
        that doctor. The "own patient" test for a Doctor user in
        Medical Records — broader than _patient_has_appointment_with,
        because a patient may only have an OPD visit or a lab order
        with a doctor and no appointment at all."""
        doctor_id = str(doctor_id or "").strip().upper()
        if not doctor_id:
            return False
        if self._patient_has_appointment_with(pid, doctor_id):
            return True
        if self.opd_ipd.list_visits(patient_id=pid,
                                    doctor_id=doctor_id):
            return True
        if self.opd_ipd.list_admissions(patient_id=pid,
                                        doctor_id=doctor_id):
            return True
        if self.lab.list_orders(patient_id=pid, doctor_id=doctor_id):
            return True
        return False

    def add_medical_record(self, pid, doctor_id, record_type, title,
                           details, apt_id=None, opd_visit_id=None,
                           date=None, created_by="system", role="Admin",
                           user_doctor_id=None):
        """Add a clinical record entry for a patient — the doctor's
        own notes on the case (diagnosis, symptoms, treatment plan).

        Roles: Admin writes under any doctor; a Doctor only for
        their OWN patients (care under their linked doctor) and
        only under that same doctor (a Doctor with no link may
        write under any doctor); a Receptionist may not write
        clinical records at all (PermissionError). Raises
        ValueError for an unknown patient / doctor / appointment /
        OPD visit, an appointment or visit that belongs to another
        patient, or a bad type / date / empty title / details.
        Returns the stored record."""
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        doctor_id = str(doctor_id or "").strip().upper()
        doc = self.doctors_map.get(doctor_id)
        if not doc:
            raise ValueError("Doctor not found.")
        if apt_id:
            apt_doc, appt = self.get_appointment_by_id(apt_id)
            if apt_doc is None or appt is None:
                raise ValueError("Appointment not found.")
            if appt["patient_id"] != pid:
                raise ValueError(
                    "That appointment belongs to another patient.")
        if opd_visit_id is not None:
            visit = self.opd_ipd.get_visit(opd_visit_id)
            if visit is None:
                raise ValueError("OPD visit not found.")
            if visit["patient_id"] != pid:
                raise ValueError(
                    "That OPD visit belongs to another patient.")
        if role == "Doctor":
            if user_doctor_id is not None \
                    and user_doctor_id.upper() != doctor_id:
                raise PermissionError(
                    "Doctors can only write medical records as their"
                    " own doctor.")
            if user_doctor_id is not None and not \
                    self._patient_has_care_with(pid, doctor_id):
                raise PermissionError(
                    "Doctors can only write medical records for their"
                    " own patients.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot write medical records.")
        return self.records.add_record(
            pid, pat["name"], doc["id"], doc["name"], record_type,
            title, details,
            apt_id=(str(apt_id).strip() if apt_id else None),
            opd_visit_id=opd_visit_id, date=date,
            created_by=created_by)

    def get_medical_record(self, record_id):
        """One clinical record entry, or None."""
        return self.records.get_record(record_id)

    def list_medical_records(self, patient_id=None, doctor_id=None,
                             record_type=None, q=None, role="Admin",
                             user_doctor_id=None):
        """Clinical record entries, newest first, optionally
        filtered by patient / doctor / type / a search string
        (part of the title or the details).

        A Doctor linked to one doctor only ever sees that doctor's
        entries, whatever they ask for (the same rule as
        appointment lists, prescriptions and lab orders). Unknown
        patients / doctors give an empty list, not an error."""
        if role == "Doctor" and user_doctor_id is not None:
            doctor_id = user_doctor_id.upper()
        if doctor_id is not None:
            doctor_id = str(doctor_id).strip().upper()
        return list(reversed(self.records.list_records(
            patient_id=patient_id, doctor_id=doctor_id,
            record_type=record_type, q=q)))

    def update_medical_record(self, record_id, role="Admin",
                              user_doctor_id=None, **fields):
        """Edit a clinical record entry — only the given fields
        change; the ID, patient and doctor never change.

        Roles: Admin edits any entry; a Doctor only entries under
        their OWN linked doctor (a Doctor with no link may edit
        any); a Receptionist may not edit clinical records at all
        (PermissionError). Raises ValueError for an unknown record,
        a linked appointment / OPD visit that belongs to another
        patient, or a bad value. Returns the updated record."""
        record = self.records.get_record(record_id)
        if record is None:
            raise ValueError("Medical record not found.")
        if role == "Doctor":
            if user_doctor_id is not None \
                    and user_doctor_id.upper() != record["doctor_id"]:
                raise PermissionError(
                    "Doctors can only edit their own medical records.")
        elif role != "Admin":
            raise PermissionError(
                f"Role {role} cannot edit medical records.")
        if "apt_id" in fields and fields["apt_id"]:
            apt_doc, appt = self.get_appointment_by_id(fields["apt_id"])
            if apt_doc is None or appt is None:
                raise ValueError("Appointment not found.")
            if appt["patient_id"] != record["patient_id"]:
                raise ValueError(
                    "That appointment belongs to another patient.")
        if "opd_visit_id" in fields \
                and fields["opd_visit_id"] is not None:
            visit = self.opd_ipd.get_visit(fields["opd_visit_id"])
            if visit is None:
                raise ValueError("OPD visit not found.")
            if visit["patient_id"] != record["patient_id"]:
                raise ValueError(
                    "That OPD visit belongs to another patient.")
        return self.records.update_record(record_id, **fields)

    def delete_medical_record(self, record_id, role="Admin"):
        """Delete a clinical record entry — only that entry goes
        away; it never touches the patient, appointments, lab
        orders, prescriptions or anything else (the timeline is
        built from the real data, so it simply stops showing the
        entry). Admin only (PermissionError otherwise). Returns
        the deleted record, or None when there is no such record."""
        if role != "Admin":
            raise PermissionError(
                "Only Admin can delete medical records.")
        return self.records.delete_record(record_id)

    def patient_history(self, pid, role="Admin", user_doctor_id=None):
        """One patient's complete history as a single timeline,
        NEWEST first — every appointment, OPD visit, IPD admission,
        lab order + result, prescription, discharge, bill, note and
        clinical record entry.

        The timeline is built by AGGREGATING the data that already
        exists — nothing is duplicated or stored separately, so it
        can never drift from the real records. Each item carries:
        date, time ("" when none), kind, title, details, doctor
        ("" when none) and ref_id (the source record's id, or the
        APT ID for appointments). Notes carry no date of their own,
        so they sit on the patient's registration date. Rows with
        no date at all sort oldest.

        Raises ValueError if the patient does not exist, and
        PermissionError when a Doctor linked to one doctor asks for
        a patient who has had no care under that doctor."""
        pat = self.patients_map.get(pid)
        if pat is None:
            raise ValueError("Patient not found.")
        if role == "Doctor" and user_doctor_id is not None and not \
                self._patient_has_care_with(pid, user_doctor_id):
            raise PermissionError(
                "Doctors can only view their own patients' medical"
                " records.")
        items = []
        seq = [0]

        def _add(date, time, kind, title, details, doctor="",
                 ref_id=None):
            seq[0] += 1
            items.append({
                "date": date or "", "time": time or "", "kind": kind,
                "title": title, "details": details,
                "doctor": doctor or "", "ref_id": ref_id,
                "_seq": seq[0],
            })

        for a in self.all_appointments():
            if a["patient_id"] != pid:
                continue
            date = a["appt_date"] or a["booked_date"] or ""
            details = f"{a['appt_type']} — {a['status']}"
            if a["reason"]:
                details += f" — {a['reason']}"
            _add(date, a["appt_time"], "appointment",
                 f"Appointment — {a['doctor_name']} ({a['token']})",
                 details, doctor=a["doctor_name"], ref_id=a["apt_id"])
        for v in self.opd_ipd.list_visits(patient_id=pid):
            details = f"{v['reason']} — {v['status']}" \
                      f" (Fee: Rs {v['fee']})"
            if v["bill_id"]:
                details += f" — Bill #{v['bill_id']}"
            _add(v["date"], v["time"], "opd_visit",
                 f"OPD Visit — {v['doctor_name']}", details,
                 doctor=v["doctor_name"], ref_id=v["id"])
        for adm in self.opd_ipd.list_admissions(patient_id=pid):
            details = f"{adm['reason']} — {adm['status']}"
            if adm["discharged_at"]:
                details += f" — Discharged {adm['discharged_at'][:10]}"
            _add(adm["admission_date"], None, "ipd_admission",
                 f"IPD Admission — {adm['ward']} Ward,"
                 f" Bed {adm['bed_no']}", details,
                 doctor=adm["doctor_name"], ref_id=adm["id"])
        for o in self.lab.list_orders(patient_id=pid):
            if o["status"] == "Completed":
                result = f"Result: {o['result_value']}"
                if o["result_unit"]:
                    result += f" {o['result_unit']}"
                if o["flag"]:
                    result += f" ({o['flag']})"
            elif o["status"] == "Cancelled":
                result = "Cancelled"
            elif o["status"] == "Sample Collected":
                result = "Sample Collected — waiting for result"
            else:
                result = "Ordered — waiting for sample"
            if o["price"]:
                result += f" — Rs {o['price']}"
            _add(o["date"], None, "lab_order",
                 f"Lab: {o['test_name']}", result,
                 doctor=o["doctor_name"], ref_id=o["id"])
        for rx in self.discharge.list_prescriptions(patient_id=pid):
            meds = "; ".join(
                f"{i['medicine']} {i['dose']} ({i['timing']},"
                f" {i['duration']})" for i in rx["items"])
            _add(rx["date"], None, "prescription",
                 f"Prescription — {rx['doctor_name']}",
                 f"{meds} — {rx['status']}",
                 doctor=rx["doctor_name"], ref_id=rx["id"])
        for d in self.discharge.discharge_history(pid):
            details = ""
            if d["bed_no"]:
                details += f"Bed {d['bed_no']} freed — "
            details += d["reason"] or "Discharged"
            if d["notes"]:
                details += f" — {d['notes']}"
            _add(d["discharged_at"][:10], d["discharged_at"][11:16],
                 "discharge", "Discharge", details, ref_id=d["id"])
        for b in self.billing.list_bills(patient_id=pid):
            _add(b["date"], None, "bill",
                 f"Bill #{b['id']} — Rs {b['total']} ({b['status']})",
                 f"Token {b['token']} — {b['doctor_name']}",
                 doctor=b["doctor_name"], ref_id=b["id"])
        node = pat["notes"].head
        while node is not None:
            _add(pat.get("registered") or "", None, "note", "Note",
                 node.val)
            node = node.next
        for r in self.records.list_records(patient_id=pid):
            details = r["details"]
            if r["apt_id"]:
                details += f" (Appointment {r['apt_id']})"
            _add(r["date"], None, "medical_record",
                 f"{r['record_type']}: {r['title']}", details,
                 doctor=r["doctor_name"], ref_id=r["id"])
        items.sort(key=lambda it: (it["date"] or "0000-00-00",
                                   it["time"] or "99:99", it["_seq"]),
                   reverse=True)
        for it in items:
            del it["_seq"]
        return items

    def history_summary(self, pid, role="Admin", user_doctor_id=None):
        """Compact counts per kind for the patient detail payload —
        how many appointments, OPD visits, admissions, lab orders,
        prescriptions, discharges, bills, notes and clinical
        records a patient has, plus the total. A Doctor asking for
        a patient who is not theirs gets the PermissionError from
        patient_history (the caller decides what to show then)."""
        items = self.patient_history(pid, role=role,
                                     user_doctor_id=user_doctor_id)
        summary = {kind: 0 for kind in self.HISTORY_KINDS}
        for it in items:
            summary[it["kind"]] += 1
        summary["total"] = len(items)
        return summary

    # ------------------------------------------------ Step 18: Wards
    def add_ward(self, name, notes="", created_by="system",
                 user_role="Admin"):
        """Add a ward (Admin only — PermissionError otherwise).
        The name is required and must be unique. A new ward starts
        with no beds; Admin adds beds to it afterwards. Returns the
        stored ward (with its beds list)."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        return self.wards.add_ward(name, notes=notes,
                                   created_by=created_by)

    def get_ward(self, ward_id):
        """One ward (with its beds list), or None."""
        return self.wards.get_ward(ward_id)

    def list_wards(self):
        """Every ward with its beds and occupancy figures."""
        return self.wards_with_occupancy()

    def update_ward(self, ward_id, user_role="Admin", **fields):
        """Edit a ward's name / notes (Admin only). Only the given
        fields change, the ID never changes. Returns the updated
        ward (with its beds list)."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        return self.wards.update_ward(ward_id, **fields)

    def delete_ward(self, ward_id, user_role="Admin"):
        """Delete a ward (Admin only). Only a ward with NO beds at
        all can be deleted — one with beds (occupied or free) is
        refused with a plain message naming the blocker, and one
        with an active admission is refused too. Admin moves the
        beds to another ward (or removes them) first. Returns the
        deleted ward, or None when there is no such ward."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        ward = self.wards.get_ward(ward_id)
        if ward is None:
            return None
        occupied = [b for b in self.bed_occupancy()
                    if b["ward_id"] == ward_id and not b["free"]]
        if occupied:
            names = ", ".join(
                f"Bed {b['bed_no']} ({b['patient_name']})"
                for b in occupied)
            raise ValueError(
                f"Ward '{ward['name']}' still has patients in it —"
                f" {names}. Discharge them first.")
        return self.wards.delete_ward(ward_id)

    def add_bed_to_ward(self, ward_id, user_role="Admin"):
        """Add a bed to a ward (Admin only). The bed gets the next
        free bed number hospital-wide. Returns the new bed number."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        if self.wards.get_ward(ward_id) is None:
            raise ValueError("Ward not found.")
        bed_no = self.wards.add_bed(ward_id)
        self._ensure_bed_slot(bed_no)
        self._persist()
        return bed_no

    def move_bed(self, bed_no, to_ward_id, user_role="Admin"):
        """Move a FREE bed to another ward (Admin only). An
        occupied bed can never be moved — ValueError naming the
        patient in it. Returns the bed's new ward."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        try:
            bed_no = int(bed_no)
        except (TypeError, ValueError):
            raise ValueError("Bed number must be a whole number.")
        if self.wards.ward_id_of_bed(bed_no) is None:
            raise ValueError(f"Bed {bed_no} does not exist.")
        if self.wards.get_ward(to_ward_id) is None:
            raise ValueError("Ward not found.")
        pid = self.beds[bed_no - 1] \
            if 0 <= bed_no - 1 < len(self.beds) else 0
        if pid != 0:
            pat = self.patients_map.get(pid)
            name = pat["name"] if pat else f"patient #{pid}"
            raise ValueError(
                f"Bed {bed_no} is occupied by {name} — an occupied"
                " bed cannot be moved.")
        return self.wards.move_bed(bed_no, to_ward_id)

    def remove_bed(self, bed_no, user_role="Admin"):
        """Remove a FREE bed from its ward (Admin only). An
        occupied bed can never be removed — ValueError naming the
        patient in it. Returns the removed bed number, or None
        when there is no such bed."""
        if user_role != "Admin":
            raise PermissionError("Only Admin can manage wards.")
        try:
            bed_no = int(bed_no)
        except (TypeError, ValueError):
            raise ValueError("Bed number must be a whole number.")
        if self.wards.ward_id_of_bed(bed_no) is None:
            return None
        pid = self.beds[bed_no - 1] \
            if 0 <= bed_no - 1 < len(self.beds) else 0
        if pid != 0:
            pat = self.patients_map.get(pid)
            name = pat["name"] if pat else f"patient #{pid}"
            raise ValueError(
                f"Bed {bed_no} is occupied by {name} — an occupied"
                " bed cannot be removed.")
        return self.wards.remove_bed(bed_no)

    def add_note(self, pid, note_text):
        p = self.patients_map.get(pid)
        if not p:
            return print("  Patient not found.")
        p["notes"].add_last(note_text)
        p["visits"] += 1
        self.undo_stack.push(("ADD_NOTE", pid))
        self._persist()
        print("  Note added.")

    def show_doctor_queue(self, doc_id):
        """Print one doctor's appointment queue in service order
        (Emergency first). Used by the Doctor role's "My Appointments"."""
        doc = self.doctors_map.get(doc_id.upper())
        if not doc:
            return print("  Doctor not found.")
        rows = sorted(doc["queue"].heap, key=lambda r: (r[0], r[1]))
        print(f"  {doc['name']} ({doc['spec']}) — {len(rows)} waiting:")
        if not rows:
            print("  Queue is empty.")
        for row in rows:
            when = _appt_when(row)
            print(f"  {row[2]} | Patient {row[3]} ({row[4]})"
                  f"{' | ' + when if when else ''}"
                  f" | {_row_status(row)}"
                  f"{' [EMERGENCY]' if row[0] == 1 else ''}")

    def add_doctor(self, doc_id, name, spec, fee):
        """Add one doctor and join them to the shift rotation.

        Raises ValueError on missing ID/name/specialty, a bad fee, or
        a duplicate doctor ID. Returns the new doctor record.
        """
        doc_id = str(doc_id or "").strip().upper()
        name = str(name or "").strip()
        spec = str(spec or "").strip()
        if not doc_id or not name or not spec:
            raise ValueError("Doctor ID, name and specialty are required.")
        if isinstance(fee, bool) or not isinstance(fee, int) or fee < 0:
            raise ValueError("Fee must be a whole number of rupees (0 or more).")
        if doc_id in self.doctors_map:
            raise ValueError("Doctor ID already exists.")
        doc = {"id": doc_id, "name": name, "spec": spec, "fee": fee,
               "queue": PriorityQueue()}
        self.doctors_map[doc_id] = doc
        self.shift_q.enqueue(f"{doc_id} - {name}")
        self._persist()
        return doc

    def doctors_menu(self, role="Admin"):
        opt = input("  1. View Doctors  2. Add Doctor: ").strip()
        if opt == "1":
            for doc in self.doctors_map.values():
                print(f"  {doc['id']} | {doc['name']} | {doc['spec']} | Fee: {doc['fee']}")
        elif opt == "2":
            if not can(role, "add_doctor"):
                return print("  Only Admin can add a doctor.")
            doc_id = input("  Doctor ID: ").strip().upper()
            name, spec = input("  Name: ").strip(), input("  Specialty: ").strip()
            fee = int(input("  Token Fee: "))
            try:
                self.add_doctor(doc_id, name, spec, fee)
            except ValueError as exc:
                return print(f"  {exc}")
            print("  Doctor added.")

    # ------------------------------------------------ Step 8: booking form helpers
    def departments(self):
        """Every department — the distinct doctor specializations,
        alphabetically. There is no separate Departments module yet;
        a doctor's specialization IS their department."""
        return sorted({doc["spec"] for doc in self.doctors_map.values()})

    def doctors_in_department(self, department):
        """Doctors in one department (specialization), by ID."""
        dept = str(department or "").strip()
        return [doc for doc in sorted(self.doctors_map.values(),
                                      key=lambda d: d["id"])
                if doc["spec"] == dept]

    def next_apt_id(self):
        """The next Appointment ID (APT-0001, APT-0002, ...) and move
        the counter on. The counter is saved in the database, so an ID
        is never handed out twice — not even after a restart. Only
        call this when a booking is really about to happen."""
        apt_id = f"APT-{self.apt_counter:04d}"
        self.apt_counter += 1
        return apt_id

    def doctor_booked_times(self, doctor_id, date):
        """The times one doctor already has booked on ``date`` — the
        availability the booking form shows, so taken slots are
        visible before a time is picked.

        Every timed appointment that day is listed (time, token,
        status, patient name), sorted by time. Cancelled and No Show
        appointments are listed too but do NOT block their slot — the
        Step 6 guard only counts ACTIVE ones. Untimed appointments
        never appear here (they have no slot to show).
        """
        if date is None:
            date = datetime.date.today().isoformat()
        else:
            date, _ = validate_appt_datetime(date, None)
        doc = self.doctors_map.get(str(doctor_id or "").upper())
        if not doc:
            raise ValueError("Doctor not found.")
        out = []
        for row in doc["queue"].heap:
            appt_date = row[7] if len(row) > 7 else None
            appt_time = row[8] if len(row) > 8 else None
            if appt_date == date and appt_time:
                out.append({
                    "time": appt_time,
                    "token": row[2],
                    "status": _row_status(row),
                    "patient_name": row[4],
                })
        out.sort(key=lambda b: b["time"])
        return out

    def book_appointment(self, doc_id, pid, is_emg=False, appt_date=None,
                         appt_time=None, appt_type=None, reason=None,
                         notes=None, status="Pending"):
        """Book an appointment and return its token (None on failure).

        Step 4: ``appt_date`` (YYYY-MM-DD, empty = today) and
        ``appt_time`` (HH:MM 24-hour, empty = no fixed time) say WHEN
        the patient should come. A bad date/time just prints the reason
        and books nothing — the CLI never crashes on it.
        Step 6: a double booking is refused — the same doctor cannot
        have two ACTIVE appointments at the same date and time. The
        new appointment starts with status Pending.
        Step 11: the booking is also refused outside the doctor's
        availability — on a hospital holiday, on a leave day, on a
        non-working day, outside working hours, inside a break, or
        overlapping an ACTIVE appointment (the guard is now
        duration-aware: a 30-minute appointment at 09:00 also blocks
        09:15). A doctor with no availability set has no hours to
        enforce, so any time is allowed.
        Step 8: ``appt_type`` is General, Follow-up or Emergency. The
        type decides the queue priority — Emergency books an E- token,
        the others an N- token (when no type is given, the old
        ``is_emg`` flag decides, so old callers keep working).
        ``reason`` and ``notes`` are stored on the appointment, and
        ``status`` may be Pending (the default) or Confirmed. The
        booking gets a unique Appointment ID (APT-0001, ...) — read it
        back with get_appointment(token). A bad type, status, reason
        or note just prints the reason and books nothing.
        """
        doc, pat = self.doctors_map.get(doc_id.upper()), self.patients_map.get(pid)
        if not doc or not pat:
            print("  Invalid doctor or patient ID.")
            return None
        if appt_type is None:
            appt_type = "Emergency" if is_emg else "General"
        else:
            appt_type = str(appt_type).strip()
            if appt_type not in APPOINTMENT_TYPES:
                print("  Type must be General, Follow-up or Emergency.")
                return None
            is_emg = appt_type == "Emergency"
        status = str(status or "Pending").strip()
        if status not in BOOKING_STATUSES:
            print("  Status at booking must be Pending or Confirmed.")
            return None
        reason = (reason or "").strip()
        notes = (notes or "").strip()
        try:
            appt_date, appt_time = validate_appt_datetime(appt_date, appt_time)
        except ValueError as exc:
            print(f"  {exc}")
            return None
        # Step 11: availability — holiday, leave, working day/hours,
        # break, and the (now duration-aware) double-booking guard.
        # A refusal prints the plain reason and books nothing.
        block_reason = self.check_availability(
            doc["id"], appt_date, appt_time)
        if block_reason is not None:
            print(f"  {block_reason}")
            return None
        apt_id = self.next_apt_id()
        try:
            token = doc["queue"].enqueue(
                is_emg, pid, pat["name"], doc["fee"], appt_date, appt_time,
                apt_id=apt_id, appt_type=appt_type, reason=reason,
                notes=notes, status=status)
        except ValueError as exc:
            print(f"  {exc}")
            return None
        pat["visits"] += 1
        self.undo_stack.push(("BOOK_APPT", doc["id"], token, pid))
        self._persist()
        row = next((r for r in doc["queue"].heap if r[2] == token), None)
        when = _appt_when(row) if row is not None else ""
        # Step 12: the booking writes a notification — the bell
        # shows it, and it links back to this appointment.
        self.notifications.add(
            "booking", "Appointment booked",
            f"{apt_id} ({token}): {pat['name']} with {doc['name']} on "
            f"{when or appt_date} — {appt_type}, {status}.",
            apt_id=apt_id, doctor_id=doc["id"])
        print(f"  Booked {apt_id} ({token}) for {pat['name']} with {doc['name']} | Fee: {doc['fee']}"
              f"{' | ' + when if when else ''} | {appt_type} | {status}")
        return token

    # ------------------------------------------------ Step 6: statuses
    def find_conflicting_appointment(self, doc_id, appt_date, appt_time,
                                     duration=None, exclude_token=None):
        """The ACTIVE appointment that already occupies ``appt_date`` +
        ``appt_time`` for ``doc_id`` — or None when the slot is free.

        Only timed appointments can collide: a booking with no fixed
        time never blocks (or is blocked by) anything, and an empty
        date/time simply has no slot to check. Cancelled and No Show
        appointments no longer occupy their slot.

        Step 11: ``duration`` (minutes) turns the check into an
        interval check — a 30-minute appointment at 09:00 also blocks
        a 09:15 booking (it runs until 09:30), while a booking at
        09:30 is fine. Without a duration it is the old exact-minute
        check. ``exclude_token`` skips one appointment — a reschedule
        never blocks its own slot.
        """
        if not appt_date or not appt_time:
            return None
        doc = self.doctors_map.get(str(doc_id or "").upper())
        if not doc:
            return None
        start = time_to_minutes(appt_time)
        for row in doc["queue"].heap:
            row_date = row[7] if len(row) > 7 else None
            row_time = row[8] if len(row) > 8 else None
            if row_date != appt_date or not row_time:
                continue
            if _row_status(row) in _INACTIVE_STATUSES:
                continue
            if exclude_token and row[2] == exclude_token:
                continue
            if duration is None:
                if row_time == appt_time:
                    return _public_appointment(doc, row)
            else:
                other_start = time_to_minutes(row_time)
                if start < other_start + duration \
                        and other_start < start + duration:
                    return _public_appointment(doc, row)
        return None

    def get_appointment(self, doc_id, token):
        """One appointment as a public dict, or None when the doctor
        or the token does not exist."""
        doc = self.doctors_map.get(str(doc_id or "").upper())
        if not doc:
            return None
        token = str(token or "").strip().upper()
        for row in doc["queue"].heap:
            if row[2] == token:
                return _public_appointment(doc, row)
        return None

    def appointment_history(self, doc_id, token):
        """Recorded status changes for one appointment, oldest first."""
        return self.status_history.history(
            str(doc_id or "").upper(), str(token or "").strip().upper())

    def update_status(self, doc_id, token, new_status, changed_by="system",
                      role="Admin", user_doctor_id=None):
        """Change an appointment's status and record the change.

        Returns the updated appointment. Raises ValueError for an
        unknown doctor/token or a status that is not one of the seven,
        and PermissionError when the role may not make this change:
        a Doctor may only move appointments in their OWN queue (their
        linked doctor; a Doctor with no link may use any queue) to
        Checked In, In Progress or Completed — Admin and Receptionist
        may set any status on any queue. Setting the status it already
        has is a no-op (no history row). The heap order never changes
        (priority/seq are untouched), and the change is saved at once.
        """
        if new_status not in APPOINTMENT_STATUSES:
            raise ValueError(
                "Status must be one of: "
                + ", ".join(APPOINTMENT_STATUSES) + ".")
        doc = self.doctors_map.get(str(doc_id or "").upper())
        if not doc:
            raise ValueError("Doctor not found.")
        token = str(token or "").strip().upper()
        idx = next((i for i, r in enumerate(doc["queue"].heap)
                    if r[2] == token), None)
        if idx is None:
            raise ValueError(f"Token {token} not found for {doc['name']}.")
        if role == "Doctor":
            if (user_doctor_id is not None
                    and user_doctor_id.upper() != doc["id"]):
                raise PermissionError(
                    "Doctors can only update appointments in their own queue.")
            if new_status not in DOCTOR_STATUSES:
                raise PermissionError(
                    "Doctors can only set Checked In, In Progress or Completed.")
        elif role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot update appointment statuses.")
        row = doc["queue"].heap[idx]
        old_status = _row_status(row)
        if old_status == new_status:
            return _public_appointment(doc, row)
        # Heap order is untouched (priority/seq never change), so the
        # heap stays valid — only the 10th field changes. Everything
        # after it (Step 8: Appointment ID, type, reason, notes) is
        # kept exactly as it was.
        doc["queue"].heap[idx] = row[:9] + (new_status,) + row[10:]
        self.status_history.record(
            doc["id"], token, old_status, new_status, changed_by)
        self._persist()
        # Step 12: a status change writes a notification — a
        # cancellation gets its own type so it stands out in the
        # bell. (A no-op — same status — notifies nobody.)
        appt = _public_appointment(doc, doc["queue"].heap[idx])
        ntype = "cancellation" if new_status == "Cancelled" else "status"
        when = _appt_when(doc["queue"].heap[idx])
        self.notifications.add(
            ntype,
            "Appointment cancelled" if new_status == "Cancelled"
            else "Status changed",
            f"{appt['apt_id'] or token} ({token}): "
            f"{appt['patient_name']} with {doc['name']}"
            f"{' on ' + when if when else ''} — {old_status} → "
            f"{new_status} (by {changed_by}).",
            apt_id=appt["apt_id"], doctor_id=doc["id"])
        return appt

    def appointments_for_date(self, date=None, doctor_id=None):
        """All appointments scheduled for ``date`` (today by default).

        Each item is a dict with token, doctor, patient, fee, emergency,
        booking date and the scheduled date/time. Sorted by time first
        (no fixed time goes last), then Emergency-first, then token
        order. Appointments booked before Step 4 have no scheduled date
        and never appear in a dated view — they still show in the
        doctor's queue. ``doctor_id`` limits the list to one doctor.
        """
        if date is None:
            date = datetime.date.today().isoformat()
        else:
            date, _ = validate_appt_datetime(date, None)
        out = []
        for doc in self.doctors_map.values():
            if doctor_id is not None and doc["id"] != doctor_id.upper():
                continue
            for row in doc["queue"].heap:
                appt_date = row[7] if len(row) > 7 else None
                if appt_date != date:
                    continue
                out.append(_public_appointment(doc, row))
        out.sort(key=lambda a: (a["appt_time"] or "99:99",
                                0 if a["emergency"] else 1,
                                a["token"]))
        return out

    def doctor_schedule(self, doctor_id, date=None):
        """One doctor's appointments for ``date`` (today by default).

        Raises ValueError if the doctor does not exist.
        """
        if doctor_id.upper() not in self.doctors_map:
            raise ValueError("Doctor not found.")
        return self.appointments_for_date(date, doctor_id)

    # ------------------------------------------------ Step 19: OPD display
    def display_queue(self, date=None, doctor_id=None):
        """The live waiting-room queue for ``date`` (today by default),
        per doctor.

        Each doctor's entry carries the appointment currently
        ``In Progress`` (``now_serving``, at most one — if somehow
        two are In Progress the first in call order is shown), the
        next up to 5 waiting appointments (``next``) and the total
        waiting count. Waiting means status Pending, Confirmed or
        Checked In, in call order: Emergency tokens first, then
        earliest time (no fixed time goes last), then token order.
        Appointments booked before Step 4 have no scheduled date and
        never appear in a dated view — the same rule as the Schedule
        view. ``doctor_id`` limits the list to one doctor.
        """
        if date is None:
            date = datetime.date.today().isoformat()
        else:
            date, _ = validate_appt_datetime(date, None)
        out = []
        for doc in sorted(self.doctors_map.values(),
                          key=lambda d: d["id"]):
            if doctor_id is not None \
                    and doc["id"] != str(doctor_id).upper():
                continue
            todays = self.appointments_for_date(date, doc["id"])
            in_progress = sorted(
                (a for a in todays if a["status"] == "In Progress"),
                key=_display_order)
            waiting = sorted(
                (a for a in todays
                 if a["status"] in WAITING_STATUSES),
                key=_display_order)
            out.append({
                "doctor_id": doc["id"],
                "doctor_name": doc["name"],
                "department": doc["spec"],
                "now_serving": in_progress[0] if in_progress else None,
                "next": waiting[:5],
                "waiting_count": len(waiting),
            })
        return out

    def display_queue_public(self, date=None):
        """The waiting-room TV payload — ONLY what a waiting room
        may see: per doctor (id, name, department) the now-serving
        token + the patient's FIRST name, and the next up to 5 waiting
        tokens (token + first name + status), plus the total waiting
        count. No phone numbers, no full names, no ages, no fees, no
        bills, no other patient data — so this endpoint is safe to
        serve without a login (a TV screen cannot log in). The
        doctor id rides along so the dashboard's control buttons
        know which queue to call — it is not patient data.
        """
        if date is None:
            date = datetime.date.today().isoformat()
        else:
            date, _ = validate_appt_datetime(date, None)
        doctors = []
        total_waiting = 0
        for entry in self.display_queue(date):
            now = entry["now_serving"]
            doctors.append({
                "doctor_id": entry["doctor_id"],
                "doctor_name": entry["doctor_name"],
                "department": entry["department"],
                "now_serving": (
                    {"token": now["token"],
                     "first_name": _first_name(now["patient_name"])}
                    if now else None),
                "next": [{"token": a["token"],
                          "first_name": _first_name(a["patient_name"]),
                          "status": a["status"]}
                         for a in entry["next"]],
                "waiting_count": entry["waiting_count"],
            })
            total_waiting += entry["waiting_count"]
        return {"date": date, "doctors": doctors,
                "total_waiting": total_waiting}

    def _display_doctor(self, doc_id, role="Admin",
                        user_doctor_id=None):
        """The doctor for a display action — or the reason it cannot
        happen. A Doctor may only call tokens in their OWN queue
        (their linked doctor; a Doctor with no link may use any
        queue) — Admin and Receptionist may call any queue.
        """
        doc = self.doctors_map.get(str(doc_id or "").upper())
        if not doc:
            raise ValueError("Doctor not found.")
        if role == "Doctor":
            if (user_doctor_id is not None
                    and user_doctor_id.upper() != doc["id"]):
                raise PermissionError(
                    "Doctors can only call tokens in their own queue.")
        elif role not in ("Admin", "Receptionist"):
            raise PermissionError(
                f"Role {role} cannot call display tokens.")
        return doc

    def call_next(self, doc_id, changed_by="system", role="Admin",
                  user_doctor_id=None):
        """Call the next token for ``doc_id`` — the first waiting
        appointment (Emergency first, then earliest time, then token
        order) moves to In Progress, recorded in the status history
        like every other status change.

        Raises ValueError when the doctor is already serving a token
        (complete it first), when nobody is waiting, or for an
        unknown doctor; PermissionError when a Doctor calls another
        doctor's queue. Returns the called appointment.
        """
        doc = self._display_doctor(doc_id, role, user_doctor_id)
        today = datetime.date.today().isoformat()
        todays = self.appointments_for_date(today, doc["id"])
        in_progress = [a for a in todays
                       if a["status"] == "In Progress"]
        if in_progress:
            raise ValueError(
                f"{doc['name']} is already serving "
                f"{in_progress[0]['token']} — complete it first.")
        waiting = sorted(
            (a for a in todays if a["status"] in WAITING_STATUSES),
            key=_display_order)
        if not waiting:
            raise ValueError(
                f"No patients waiting for {doc['name']}.")
        return self.update_status(
            doc["id"], waiting[0]["token"], "In Progress",
            changed_by=changed_by, role=role,
            user_doctor_id=user_doctor_id)

    def call_again(self, doc_id, role="Admin", user_doctor_id=None):
        """Re-announce the token a doctor is currently serving —
        the appointment now In Progress — WITHOUT changing its
        status (no history row, nothing moves).

        Raises ValueError when nobody is being served right now or
        for an unknown doctor; PermissionError when a Doctor calls
        another doctor's queue. Returns the appointment being
        served.
        """
        doc = self._display_doctor(doc_id, role, user_doctor_id)
        today = datetime.date.today().isoformat()
        todays = self.appointments_for_date(today, doc["id"])
        in_progress = sorted(
            (a for a in todays if a["status"] == "In Progress"),
            key=_display_order)
        if not in_progress:
            raise ValueError(
                f"No token is being served for {doc['name']} "
                "right now.")
        return in_progress[0]

    # ------------------------------------------------ Step 11: availability & scheduling
    def check_availability(self, doc_id, appt_date, appt_time,
                           exclude_token=None):
        """Why a booking at ``appt_date`` + ``appt_time`` for ``doc_id``
        is NOT allowed — or None when it is allowed.

        Step 11, in order: (a) the date is a hospital holiday, (b) the
        doctor is on leave that day, (c) the date is not one of the
        doctor's working days, (d) the time is outside the working
        hours, (e) the time falls inside a break, (f) the slot
        overlaps an ACTIVE appointment — the Step 6 guard, now
        duration-aware (with a 30-minute consultation a 09:00
        appointment also blocks 09:15). When the doctor has no
        availability set, only the holiday/leave checks apply and any
        time is allowed — the booking form says so plainly. An untimed
        booking (no fixed time) only runs the date checks (holiday,
        leave, working day). ``exclude_token`` skips one appointment
        (a reschedule never blocks its own slot). Raises ValueError
        for an unknown doctor or a bad date.
        """
        doc = self.doctors_map.get(str(doc_id or "").upper())
        if not doc:
            raise ValueError("Doctor not found.")
        appt_date, appt_time = validate_appt_datetime(appt_date, appt_time)
        holiday = self.availability.holiday_on(appt_date)
        if holiday is not None:
            return (f"Hospital is closed on {appt_date} ({holiday}) — "
                    "no appointments that day.")
        if self.availability.is_on_leave(doc["id"], appt_date):
            return f"{doc['name']} is on leave on {appt_date}."
        avail = self.availability.get(doc["id"])
        duration = None
        if avail is not None:
            duration = avail["duration_minutes"]
            day = weekday_name(appt_date)
            if day not in avail["working_days"]:
                return (f"{doc['name']} does not work on "
                        f"{WEEKDAY_NAMES[day]}s ({appt_date}).")
            if appt_time:
                start = time_to_minutes(appt_time)
                work_start = time_to_minutes(avail["start_time"])
                work_end = time_to_minutes(avail["end_time"])
                if start < work_start or start + duration > work_end:
                    return (f"{doc['name']} works {avail['start_time']}–"
                            f"{avail['end_time']} — {appt_time} is outside "
                            "working hours.")
                for bs, be in avail["breaks"]:
                    if start < time_to_minutes(be) \
                            and time_to_minutes(bs) < start + duration:
                        return (f"{appt_time} falls in {doc['name']}'s break "
                                f"({bs}–{be}).")
        if appt_time:
            conflict = self.find_conflicting_appointment(
                doc["id"], appt_date, appt_time, duration=duration,
                exclude_token=exclude_token)
            if conflict is not None:
                if duration is not None:
                    end = minutes_to_time(
                        time_to_minutes(conflict["appt_time"]) + duration)
                    return (f"{doc['name']} already has an appointment at "
                            f"{appt_date} {appt_time} (token "
                            f"{conflict['token']}, {conflict['status']}) — "
                            f"it runs until {end}. Pick another time.")
                return (f"{doc['name']} already has an appointment at "
                        f"{appt_date} {appt_time} (token {conflict['token']}, "
                        f"{conflict['status']}). Pick another time.")
        return None

    def availability_slots(self, doctor_id, date=None):
        """The bookable slots for one doctor on one date (today by
        default) — Step 11.

        Returns {"doctor_id", "date", "availability", "slots",
        "booked", "unavailable_reason"}: "availability" is the
        doctor's working pattern (None when not set yet — then any
        time is allowed and "slots" is empty); "slots" is every start
        time from the working hours minus breaks, in
        consultation-duration steps, each marked available or booked
        (with the blocking token); "booked" is the same booked-times
        list the booking form already shows; "unavailable_reason"
        says plainly why there are no slots (holiday, leave, not a
        working day) — None when slots exist or availability is
        simply not set. Raises ValueError for an unknown doctor or a
        bad date.
        """
        doc = self.doctors_map.get(str(doctor_id or "").upper())
        if not doc:
            raise ValueError("Doctor not found.")
        date, _ = validate_appt_datetime(date, None)
        booked = self.doctor_booked_times(doc["id"], date)
        avail = self.availability.get(doc["id"])
        # With no time, check_availability runs only the date checks
        # (holiday / leave / working day) — exactly what decides
        # whether ANY slot exists that day.
        reason = self.check_availability(doc["id"], date, None)
        slots = []
        if avail is not None and reason is None:
            start = time_to_minutes(avail["start_time"])
            end = time_to_minutes(avail["end_time"])
            duration = avail["duration_minutes"]
            breaks = [(time_to_minutes(bs), time_to_minutes(be))
                      for bs, be in avail["breaks"]]
            t = start
            while t + duration <= end:
                in_break = any(t < be and bs < t + duration
                               for bs, be in breaks)
                if not in_break:
                    taken = self.find_conflicting_appointment(
                        doc["id"], date, minutes_to_time(t),
                        duration=duration)
                    slots.append({
                        "time": minutes_to_time(t),
                        "available": taken is None,
                        "token": taken["token"] if taken else None,
                    })
                t += duration
        return {"doctor_id": doc["id"], "date": date,
                "availability": avail, "slots": slots,
                "booked": booked, "unavailable_reason": reason}

    def set_doctor_availability(self, doctor_id, working_days, start_time,
                                end_time, duration_minutes, breaks=None,
                                role="Admin"):
        """Save a doctor's working pattern (Admin only).

        ``working_days`` is e.g. ["Mon", "Tue", "Wed", "Thu", "Fri"];
        ``breaks`` is e.g. ["13:00-14:00"]. Returns the saved record.
        Raises PermissionError when the role is not Admin, ValueError
        for an unknown doctor or a bad pattern.
        """
        if role != "Admin":
            raise PermissionError(
                "Only Admin can set doctor availability.")
        doc = self.doctors_map.get(str(doctor_id or "").strip().upper())
        if not doc:
            raise ValueError("Doctor not found.")
        record = self.availability.set(
            doc["id"], working_days, start_time, end_time,
            duration_minutes, breaks)
        # Step 12: a schedule change notifies Admin/Receptionist
        # (and the doctor themself) — the bell shows it.
        days = ", ".join(record["working_days"])
        self.notifications.add(
            "schedule", "Doctor schedule changed",
            f"{doc['name']}'s working hours set: {days}, "
            f"{record['start_time']}–{record['end_time']}, "
            f"{record['duration_minutes']} min per patient.",
            doctor_id=doc["id"])
        return record

    def get_doctor_availability(self, doctor_id):
        """One doctor's working pattern, or None when not set yet."""
        doc = self.doctors_map.get(str(doctor_id or "").strip().upper())
        if not doc:
            raise ValueError("Doctor not found.")
        return self.availability.get(doc["id"])

    def clear_doctor_availability(self, doctor_id, role="Admin"):
        """Remove a doctor's working pattern (Admin only) — back to
        "not set", so any time is allowed again. Returns True when a
        pattern was actually removed."""
        if role != "Admin":
            raise PermissionError(
                "Only Admin can clear doctor availability.")
        doc = self.doctors_map.get(str(doctor_id or "").strip().upper())
        if not doc:
            raise ValueError("Doctor not found.")
        cleared = self.availability.clear(doc["id"])
        if cleared:
            # Step 12: clearing is a schedule change too.
            self.notifications.add(
                "schedule", "Doctor schedule changed",
                f"{doc['name']}'s working hours cleared — any time "
                "is allowed again.",
                doctor_id=doc["id"])
        return cleared

    def add_doctor_leave(self, doctor_id, start_date, end_date, reason="",
                         role="Admin", user_doctor_id=None):
        """Record leave for a doctor (Admin: any doctor; Doctor: only
        themself — the linked doctor_id must match). Returns the saved
        leave row (with its id). Raises PermissionError or ValueError.
        """
        if role == "Doctor":
            if user_doctor_id is None or user_doctor_id.upper() \
                    != str(doctor_id or "").strip().upper():
                raise PermissionError(
                    "Doctors can only add leave for themselves.")
        elif role != "Admin":
            raise PermissionError(
                "Only Admin can add leave for a doctor.")
        doc = self.doctors_map.get(str(doctor_id or "").strip().upper())
        if not doc:
            raise ValueError("Doctor not found.")
        row = self.availability.add_leave(
            doc["id"], start_date, end_date, reason)
        # Step 12: leave is a schedule change — notify.
        self.notifications.add(
            "schedule", "Doctor on leave",
            f"{doc['name']} is on leave {row['start_date']} to "
            f"{row['end_date']}"
            + (f" ({row['reason']})" if row["reason"] else "") + ".",
            doctor_id=doc["id"])
        return row

    def list_doctor_leaves(self, doctor_id=None, role="Admin",
                           user_doctor_id=None):
        """Leave rows, oldest first — all doctors, one doctor, or (for
        a Doctor user) only their own leave. Raises ValueError for an
        unknown doctor."""
        if role == "Doctor" and user_doctor_id:
            doctor_id = user_doctor_id
        if doctor_id:
            doc = self.doctors_map.get(str(doctor_id).strip().upper())
            if not doc:
                raise ValueError("Doctor not found.")
            doctor_id = doc["id"]
        return self.availability.leaves(doctor_id)

    def delete_doctor_leave(self, leave_id, role="Admin",
                            user_doctor_id=None):
        """Delete one leave row (Admin: any; Doctor: only their own).

        Raises ValueError when the leave does not exist.
        """
        try:
            leave_id = int(leave_id)
        except (TypeError, ValueError):
            raise ValueError("Leave ID must be a number.")
        row = next((r for r in self.availability.leaves()
                    if r["id"] == leave_id), None)
        if row is None:
            raise ValueError("Leave not found.")
        if role == "Doctor":
            if user_doctor_id is None \
                    or user_doctor_id.upper() != row["doctor_id"]:
                raise PermissionError(
                    "Doctors can only delete their own leave.")
        elif role != "Admin":
            raise PermissionError(
                "Only Admin can delete leave.")
        deleted = self.availability.delete_leave(leave_id)
        if deleted:
            # Step 12: removing leave is a schedule change too.
            doc = self.doctors_map.get(row["doctor_id"])
            name = doc["name"] if doc else row["doctor_id"]
            self.notifications.add(
                "schedule", "Doctor leave removed",
                f"Leave removed for {name} ({row['start_date']} to "
                f"{row['end_date']}).",
                doctor_id=row["doctor_id"])
        return deleted

    def add_holiday(self, date, name, role="Admin"):
        """Add a hospital holiday (Admin only). Returns the saved row
        (with its id). Raises PermissionError or ValueError (bad date,
        empty name, or a date that is already a holiday)."""
        if role != "Admin":
            raise PermissionError("Only Admin can add holidays.")
        row = self.availability.add_holiday(date, name)
        # Step 12: a holiday closes the whole hospital — notify
        # everyone (hospital-wide: no doctor_id).
        self.notifications.add(
            "schedule", "Hospital holiday added",
            f"Hospital holiday: {row['name']} ({row['date']}) — no "
            "appointments that day.",
            doctor_id=None)
        return row

    def list_holidays(self):
        """Every hospital holiday, earliest first."""
        return self.availability.holidays()

    def delete_holiday(self, holiday_id, role="Admin"):
        """Delete one holiday (Admin only). Raises ValueError when it
        does not exist."""
        if role != "Admin":
            raise PermissionError("Only Admin can delete holidays.")
        try:
            holiday_id = int(holiday_id)
        except (TypeError, ValueError):
            raise ValueError("Holiday ID must be a number.")
        row = next((h for h in self.availability.holidays()
                    if h["id"] == holiday_id), None)
        if row is None:
            raise ValueError("Holiday not found.")
        self.availability.delete_holiday(holiday_id)
        # Step 12: removing a holiday is a schedule change too.
        self.notifications.add(
            "schedule", "Hospital holiday removed",
            f"Hospital holiday removed: {row['name']} ({row['date']}).",
            doctor_id=None)
        return True

    # ------------------------------------------------ Step 12: notifications
    def refresh_reminders(self, today=None):
        """Create tomorrow's appointment reminders (once each).

        Called by the server before the bell / notifications list is
        read, and by the CLI notifications menu — so a reminder is
        never missed and never duplicated.
        """
        return self.notifications.generate_tomorrow_reminders(self, today)

    def list_notifications(self, role="Admin", user_doctor_id=None,
                           ntype=None, unread_only=False, limit=100):
        """Notifications this user may see, newest first.

        A Doctor linked to one doctor sees only their own queue's
        notifications plus hospital-wide ones; Admin and
        Receptionist see everything.
        """
        doctor_id = user_doctor_id if role == "Doctor" else None
        return self.notifications.list(
            doctor_id=doctor_id, ntype=ntype,
            unread_only=unread_only, limit=limit)

    def unread_notifications_count(self, role="Admin",
                                   user_doctor_id=None):
        """How many unread notifications this user has — the bell badge."""
        doctor_id = user_doctor_id if role == "Doctor" else None
        return self.notifications.unread_count(doctor_id=doctor_id)

    def mark_notification_read(self, notification_id, role="Admin",
                               user_doctor_id=None):
        """Mark one notification read. False when it does not exist
        or is not visible to this user."""
        doctor_id = user_doctor_id if role == "Doctor" else None
        return self.notifications.mark_read(notification_id,
                                            doctor_id=doctor_id)

    def mark_all_notifications_read(self, role="Admin",
                                    user_doctor_id=None):
        """Mark every visible notification read. Returns how many
        were marked."""
        doctor_id = user_doctor_id if role == "Doctor" else None
        return self.notifications.mark_all_read(doctor_id=doctor_id)

    # ------------------------------------------------ Step 12: reports & analytics
    def appointment_report(self, period="daily", date=None,
                           doctor_id=None, department=None):
        """Appointments + money for a day, a week or a month.

        ``period`` is daily (one date), weekly (the Monday–Sunday
        week holding ``date``) or monthly (the whole month of
        ``date``); ``date`` defaults to today. ``doctor_id`` /
        ``department`` narrow the report to one doctor or
        department. A Doctor user passes their own doctor_id (the
        server enforces it) — they only ever see their own queue's
        figures.

        Counts come from the appointments SCHEDULED in the period
        (undated rows booked before Step 4 never sit in a dated
        view). Money comes from bills DATED in the period: revenue
        is Paid bills only, unpaid_total is what is still owed.
        Rates are 0 when there are no appointments. Step 14: the
        report also carries "lab" — lab orders in the same period
        (ordered / collected / completed / cancelled) and lab
        revenue (Completed orders' prices only).
        """
        if period not in ("daily", "weekly", "monthly"):
            raise ValueError(
                "Period must be daily, weekly or monthly.")
        if date in (None, ""):
            ref = datetime.date.today()
        else:
            try:
                ref = datetime.date.fromisoformat(str(date).strip())
            except ValueError:
                raise ValueError(
                    "Date must look like YYYY-MM-DD (e.g. 2026-11-28).")
        if period == "daily":
            start, end = ref, ref
        elif period == "weekly":
            start = ref - datetime.timedelta(days=ref.weekday())
            end = start + datetime.timedelta(days=6)
        else:
            start = ref.replace(day=1)
            if ref.month == 12:
                end = datetime.date(ref.year + 1, 1, 1) \
                    - datetime.timedelta(days=1)
            else:
                end = datetime.date(ref.year, ref.month + 1, 1) \
                    - datetime.timedelta(days=1)
        if doctor_id:
            doctor_id = str(doctor_id).strip().upper()
            if doctor_id not in self.doctors_map:
                raise ValueError("Doctor not found.")
        if department:
            department = str(department).strip()
        rows = self.calendar_appointments(
            start.isoformat(), end.isoformat(),
            doctor_id=doctor_id, department=department)
        by_status = {s: 0 for s in APPOINTMENT_STATUSES}
        for a in rows:
            by_status[a["status"]] = by_status.get(a["status"], 0) + 1
        total = len(rows)
        completed = by_status["Completed"]
        cancelled = by_status["Cancelled"]
        no_show = by_status["No Show"]

        def _rate(n):
            return round(100 * n / total, 1) if total else 0

        # Per-doctor and per-department breakdowns (only doctors /
        # departments inside the filters).
        per_doctor = []
        for doc in sorted(self.doctors_map.values(),
                          key=lambda d: d["name"]):
            if doctor_id and doc["id"] != doctor_id:
                continue
            if department and doc["spec"] != department:
                continue
            mine = [a for a in rows if a["doctor_id"] == doc["id"]]
            per_doctor.append({
                "doctor_id": doc["id"], "name": doc["name"],
                "department": doc["spec"],
                "appointments": len(mine),
                "completed": sum(1 for a in mine
                                 if a["status"] == "Completed"),
                "cancelled": sum(1 for a in mine
                                 if a["status"] == "Cancelled"),
                "no_show": sum(1 for a in mine
                               if a["status"] == "No Show"),
            })
        dept_names = sorted({d["department"] for d in per_doctor})
        per_department = []
        for name in dept_names:
            mine = [a for a in rows if a["department"] == name]
            per_department.append({
                "name": name, "appointments": len(mine),
                "completed": sum(1 for a in mine
                                 if a["status"] == "Completed"),
                "cancelled": sum(1 for a in mine
                                 if a["status"] == "Cancelled"),
                "no_show": sum(1 for a in mine
                               if a["status"] == "No Show"),
            })
        # Money: bills dated inside the period, narrowed to the same
        # doctor / department. A bill's doctor may have been deleted
        # since — those bills count only in the unfiltered report.
        revenue = 0
        unpaid_total = 0
        for bill in self.billing.list_bills():
            if not (start.isoformat() <= bill["date"] <= end.isoformat()):
                continue
            bdoc = self.doctors_map.get(bill["doctor_id"])
            if doctor_id and bill["doctor_id"] != doctor_id:
                continue
            if department and (bdoc is None
                               or bdoc["spec"] != department):
                continue
            if bill["status"] == "Paid":
                revenue += bill["total"]
            else:
                unpaid_total += bill["total"]
        # Step 14 (Laboratory): lab orders in the same period, with
        # the same doctor / department filters — revenue is the
        # prices of Completed orders only.
        lab = self.lab_summary(start.isoformat(), end.isoformat(),
                               doctor_id=doctor_id,
                               department=department)
        # Step 15 (OPD / IPD): OPD visits in the same period, with
        # the same doctor / department filters, plus current
        # admissions and bed occupancy right now (hospital-wide —
        # never narrowed by doctor).
        opd_ipd = self.opd_ipd_summary(start.isoformat(),
                                       end.isoformat(),
                                       doctor_id=doctor_id,
                                       department=department)
        # Step 16 (Staff): staff figures right now (hospital-wide —
        # never narrowed by doctor or department).
        staff = self.staff_summary()
        # Appointments per day in the range (the bar chart).
        per_day = []
        day = start
        while day <= end:
            per_day.append({
                "date": day.isoformat(),
                "count": sum(1 for a in rows
                             if a["appt_date"] == day.isoformat()),
            })
            day += datetime.timedelta(days=1)
        return {
            "period": period, "date": ref.isoformat(),
            "from": start.isoformat(), "to": end.isoformat(),
            "doctor_id": doctor_id, "department": department,
            "total": total, "by_status": by_status,
            "completed": completed, "cancelled": cancelled,
            "no_show": no_show,
            "completion_rate": _rate(completed),
            "cancellation_rate": _rate(cancelled),
            "no_show_rate": _rate(no_show),
            "per_doctor": per_doctor,
            "per_department": per_department,
            "revenue": revenue, "unpaid_total": unpaid_total,
            "lab": lab, "opd_ipd": opd_ipd, "staff": staff,
            "per_day": per_day,
            "cancelled_list": [a for a in rows
                               if a["status"] == "Cancelled"],
            "no_show_list": [a for a in rows
                             if a["status"] == "No Show"],
        }

    def report_to_csv(self, report):
        """The report as a CSV string — sections with plain rows.

        Opens in Excel: summary, by-status, per-doctor,
        per-department, per-day, then the cancelled and no-show
        appointments.
        """
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["City Care Hospital — Appointments Report"])
        writer.writerow(["Period", report["period"].title(),
                         "From", report["from"], "To", report["to"]])
        if report.get("doctor_id"):
            writer.writerow(["Doctor", report["doctor_id"]])
        if report.get("department"):
            writer.writerow(["Department", report["department"]])
        writer.writerow([])
        writer.writerow(["Summary"])
        writer.writerow(["Total appointments", report["total"]])
        writer.writerow(["Completed", report["completed"],
                         f"{report['completion_rate']}%"])
        writer.writerow(["Cancelled", report["cancelled"],
                         f"{report['cancellation_rate']}%"])
        writer.writerow(["No Show", report["no_show"],
                         f"{report['no_show_rate']}%"])
        writer.writerow(["Revenue (Paid bills, Rs)", report["revenue"]])
        writer.writerow(["Unpaid in period (Rs)", report["unpaid_total"]])
        writer.writerow([])
        writer.writerow(["Laboratory"])
        lab = report.get("lab") or {}
        writer.writerow(["Lab tests ordered", lab.get("ordered", 0)])
        writer.writerow(["Samples collected", lab.get("collected", 0)])
        writer.writerow(["Lab tests completed", lab.get("completed", 0)])
        writer.writerow(["Lab tests cancelled", lab.get("cancelled", 0)])
        writer.writerow(["Lab revenue (Completed, Rs)",
                         lab.get("revenue", 0)])
        writer.writerow([])
        writer.writerow(["OPD / IPD"])
        opd_ipd = report.get("opd_ipd") or {}
        writer.writerow(["OPD visits (in period)",
                         opd_ipd.get("opd_total", 0)])
        writer.writerow(["OPD visits completed",
                         opd_ipd.get("opd_completed", 0)])
        writer.writerow(["OPD visits waiting / in consultation",
                         opd_ipd.get("opd_waiting", 0),
                         opd_ipd.get("opd_in_consultation", 0)])
        writer.writerow(["OPD visits cancelled",
                         opd_ipd.get("opd_cancelled", 0)])
        writer.writerow(["Current admissions",
                         opd_ipd.get("admissions_current", 0)])
        writer.writerow(["Beds occupied",
                         f"{opd_ipd.get('beds_occupied', 0)}"
                         f" / {opd_ipd.get('beds_total', 0)}"
                         f" ({opd_ipd.get('bed_occupancy_pct', 0)}%)"])
        # Step 18: the same occupancy broken down per ward.
        for w in (opd_ipd.get("wards") or []):
            writer.writerow([f"Ward — {w['name']} beds occupied",
                             f"{w['occupied']} / {w['total']}"
                             f" ({w['occupancy_pct']}%)"])
        writer.writerow([])
        writer.writerow(["Staff"])
        staff = report.get("staff") or {}
        writer.writerow(["Total staff", staff.get("total", 0)])
        writer.writerow(["Active staff", staff.get("active", 0)])
        writer.writerow(["Staff on leave", staff.get("on_leave", 0)])
        writer.writerow(["Staff who left", staff.get("left", 0)])
        for role_name in sorted((staff.get("per_role") or {})):
            writer.writerow([f"Staff — {role_name}",
                             staff["per_role"][role_name]])
        writer.writerow([])
        writer.writerow(["By status"])
        writer.writerow(["Status", "Count"])
        for status in APPOINTMENT_STATUSES:
            writer.writerow([status, report["by_status"][status]])
        writer.writerow([])
        writer.writerow(["Per doctor"])
        writer.writerow(["Doctor", "Department", "Appointments",
                         "Completed", "Cancelled", "No Show"])
        for d in report["per_doctor"]:
            writer.writerow([f"{d['name']} ({d['doctor_id']})",
                             d["department"], d["appointments"],
                             d["completed"], d["cancelled"], d["no_show"]])
        writer.writerow([])
        writer.writerow(["Per department"])
        writer.writerow(["Department", "Appointments", "Completed",
                         "Cancelled", "No Show"])
        for d in report["per_department"]:
            writer.writerow([d["name"], d["appointments"],
                             d["completed"], d["cancelled"], d["no_show"]])
        writer.writerow([])
        writer.writerow(["Appointments per day"])
        writer.writerow(["Date", "Count"])
        for d in report["per_day"]:
            writer.writerow([d["date"], d["count"]])
        writer.writerow([])
        writer.writerow(["Cancelled appointments"])
        writer.writerow(["Appointment ID", "Patient", "Doctor", "Date",
                         "Time", "Type"])
        for a in report["cancelled_list"]:
            writer.writerow([a.get("apt_id") or "", a["patient_name"],
                             a["doctor_name"], a["appt_date"] or "",
                             a["appt_time"] or "", a["appt_type"]])
        writer.writerow([])
        writer.writerow(["No-show appointments"])
        writer.writerow(["Appointment ID", "Patient", "Doctor", "Date",
                         "Time", "Type"])
        for a in report["no_show_list"]:
            writer.writerow([a.get("apt_id") or "", a["patient_name"],
                             a["doctor_name"], a["appt_date"] or "",
                             a["appt_time"] or "", a["appt_type"]])
        return out.getvalue()

    # ------------------------------------------------ Step 9: appointments table + details
    def all_appointments(self, doctor_id=None):
        """Every appointment as a public dict (all doctors, or one).

        The table, the exports and the dashboard all read from here,
        so the numbers are the same everywhere.
        """
        out = []
        for doc in self.doctors_map.values():
            if doctor_id is not None and doc["id"] != str(doctor_id).upper():
                continue
            for row in doc["queue"].heap:
                out.append(_public_appointment(doc, row))
        return out

    # ------------------------------------------------ Step 10: calendar
    def calendar_appointments(self, from_date=None, to_date=None,
                              doctor_id=None, department=None):
        """Every appointment scheduled in [from_date, to_date]
        (both inclusive), time-ordered within each day.

        Defaults: from today to 30 days ahead. ``doctor_id`` limits
        the list to one doctor; ``department`` (a doctor
        specialization) limits it to that department. Rows with no
        scheduled date (booked before Step 4) have no day to sit on
        and never appear in a dated view — same as Schedule. Rows
        with a date but no fixed time DO appear (time sorts last).
        Cancelled / No Show rows are included — the calendar shows
        the day as it really is. Raises ValueError on a bad date or
        when from_date is after to_date.
        """
        if from_date in (None, ""):
            from_date = datetime.date.today().isoformat()
        else:
            from_date, _ = validate_appt_datetime(from_date, None)
        if to_date in (None, ""):
            to_date = (datetime.date.today()
                       + datetime.timedelta(days=30)).isoformat()
        else:
            to_date, _ = validate_appt_datetime(to_date, None)
        if from_date > to_date:
            raise ValueError(
                "The start date must not be after the end date.")
        if doctor_id:
            doctor_id = str(doctor_id).strip().upper()
            if doctor_id not in self.doctors_map:
                raise ValueError("Doctor not found.")
        if department:
            department = str(department).strip()
        out = []
        for a in self.all_appointments(doctor_id):
            if not a["appt_date"]:
                continue
            if not (from_date <= a["appt_date"] <= to_date):
                continue
            if department and a["department"] != department:
                continue
            out.append(a)
        out.sort(key=lambda a: (a["appt_date"],
                                a["appt_time"] or "99:99",
                                0 if a["emergency"] else 1,
                                a["token"]))
        return out

    def get_appointment_by_id(self, apt_id):
        """(doctor dict, public appointment) for an Appointment ID.

        Returns (None, None) when there is no such appointment. Rows
        booked before Step 8 have no APT ID — for those, "D1:N-1"
        (doctor ID, colon, token) also works, so old appointments
        stay viewable.
        """
        ref = str(apt_id or "").strip()
        if not ref:
            return None, None
        for doc in self.doctors_map.values():
            for row in doc["queue"].heap:
                if len(row) > 10 and row[10] and row[10] == ref:
                    return doc, _public_appointment(doc, row)
        if ":" in ref:
            doc_id, _, token = ref.partition(":")
            doc_id = doc_id.strip().upper()
            doc = self.doctors_map.get(doc_id)
            if doc is not None:
                appt = self.get_appointment(doc_id, token.strip())
                if appt is not None:
                    return doc, appt
        return None, None

    def appointment_detail(self, apt_id):
        """Everything the details page needs for one appointment.

        The appointment, its patient (with Father Name / Phone /
        Gender), its doctor, the payment status from billing (a bill
        is found by doctor + token — a token is billed only once) and
        the recorded status history. None when the ID is unknown.
        """
        doc, appt = self.get_appointment_by_id(apt_id)
        if doc is None:
            return None
        pat = self.patients_map.get(appt["patient_id"])
        if pat is not None:
            patient = _public_patient(pat)
        else:
            # The patient record is gone (a deleted patient's
            # appointments go with them, so this should not happen)
            # — show what the appointment row still remembers.
            patient = {"id": appt["patient_id"],
                       "name": appt["patient_name"], "age": None,
                       "problem": "", "visits": 0, "notes": [],
                       "registered": None, "father_name": "",
                       "phone": "", "gender": ""}
        bill = self.billing.find_bill_by_token(doc["id"], appt["token"])
        if bill is not None:
            # get_bill adds the computed total (the stored bill only
            # carries its line items).
            bill = self.billing.get_bill(bill["id"])
        payment = {"billed": bill is not None,
                   "bill_id": bill["id"] if bill else None,
                   "status": bill["status"] if bill else None,
                   "total": bill["total"] if bill else None}
        return {
            "appointment": appt,
            "patient": patient,
            "doctor": {"id": doc["id"], "name": doc["name"],
                       "spec": doc["spec"], "fee": doc["fee"]},
            "payment": payment,
            "history": self.appointment_history(doc["id"], appt["token"]),
        }

    def filter_appointments(self, search=None, date=None, doctor_id=None,
                            department=None, status=None, sort="date",
                            order="asc"):
        """Every appointment that matches the filters, sorted.

        * ``search`` matches part of the patient name, the APT ID or
          the token (case-insensitive).
        * ``date`` is an exact appointment date — rows with no
          scheduled date never match a date filter.
        * ``sort`` is date, time, patient_name, doctor_name or
          status; ``order`` is asc or desc. Rows with no date/time
          sort last when ascending (first when descending).
        Raises ValueError on a bad sort/order/date/doctor/status.
        The list endpoint paginates this; the exports take it whole.
        """
        if sort not in ("date", "time", "patient_name", "doctor_name",
                        "status"):
            raise ValueError(
                "Sort must be date, time, patient_name, doctor_name or status.")
        if order not in ("asc", "desc"):
            raise ValueError("Order must be asc or desc.")
        if date:
            date, _ = validate_appt_datetime(date, None)
        if doctor_id:
            doctor_id = str(doctor_id).strip().upper()
            if doctor_id not in self.doctors_map:
                raise ValueError("Doctor not found.")
        if department:
            department = str(department).strip()
        if status:
            status = str(status).strip()
            if status not in APPOINTMENT_STATUSES:
                raise ValueError(
                    "Status must be one of: "
                    + ", ".join(APPOINTMENT_STATUSES) + ".")
        search = str(search or "").strip().lower()
        out = []
        for a in self.all_appointments(doctor_id):
            if search and not (search in a["patient_name"].lower()
                               or search in (a["apt_id"] or "").lower()
                               or search in a["token"].lower()):
                continue
            if date and a["appt_date"] != date:
                continue
            if department and a["department"] != department:
                continue
            if status and a["status"] != status:
                continue
            out.append(a)

        def _key(a):
            if sort == "date":
                return (a["appt_date"] or "9999-12-31",
                        a["appt_time"] or "99:99", a["token"])
            if sort == "time":
                return (a["appt_time"] or "99:99",
                        a["appt_date"] or "9999-12-31", a["token"])
            if sort == "patient_name":
                return (a["patient_name"].lower(),
                        a["appt_date"] or "9999-12-31", a["token"])
            if sort == "doctor_name":
                return (a["doctor_name"].lower(),
                        a["appt_date"] or "9999-12-31", a["token"])
            return (a["status"], a["appt_date"] or "9999-12-31",
                    a["token"])

        out.sort(key=_key, reverse=(order == "desc"))
        return out

    def list_appointments(self, search=None, date=None, doctor_id=None,
                          department=None, status=None, sort="date",
                          order="asc", page=1, per_page=10):
        """One page of the filtered, sorted appointments + the counts.

        ``page`` starts at 1 and is clamped to the last page;
        ``per_page`` is clamped to 1–100 (default 10). Bad page /
        per_page values raise ValueError; bad filters raise the same
        ValueError as ``filter_appointments``.
        """
        try:
            page = int(page)
        except (TypeError, ValueError):
            raise ValueError("Page must be a whole number.")
        try:
            per_page = int(per_page)
        except (TypeError, ValueError):
            raise ValueError("Per page must be a whole number.")
        page = max(1, page)
        per_page = min(100, max(1, per_page))
        rows = self.filter_appointments(
            search=search, date=date, doctor_id=doctor_id,
            department=department, status=status, sort=sort, order=order)
        total = len(rows)
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, pages)
        start = (page - 1) * per_page
        return {"appointments": rows[start:start + per_page],
                "total": total, "page": page,
                "per_page": per_page, "pages": pages}

    def edit_appointment(self, apt_id, date=None, time=None, appt_type=None,
                         reason=None, notes=None, role="Admin",
                         user_doctor_id=None):
        """Change an appointment's date/time/type/reason/notes.

        Only the fields you pass change — None means "leave it".
        An empty date also leaves it (an appointment always has a
        date); an empty time clears it to "no fixed time"; an empty
        reason/note clears that field. Returns the updated
        appointment. Raises ValueError for an unknown appointment, a
        bad value, or a reschedule onto a slot the doctor already
        has taken (the Step 6 guard, re-run here — the appointment
        itself never blocks its own slot), and PermissionError when
        the role may not edit details: only Admin and Receptionist
        may — a Doctor may only update the consultation status
        (Step 6) and never edits an appointment's details. Step 11:
        a reschedule also re-runs ALL the availability checks
        (holiday, leave, working day/hours, break, duration-aware
        overlap), so an appointment can never be moved outside the
        doctor's working hours.

        A type change that flips the queue priority (Emergency <->
        General/Follow-up) changes the priority field in place and
        re-orders the queue — the token stays the same, so the bill
        and the status history (both keyed by doctor + token) stay
        linked to the appointment. The APT ID, the status and the
        history are never touched by an edit.
        """
        if role not in ("Admin", "Receptionist"):
            raise PermissionError(
                "Doctors cannot edit appointment details — they can only "
                "update the consultation status.")
        doc, appt = self.get_appointment_by_id(apt_id)
        if doc is None:
            raise ValueError("Appointment not found.")
        row = next((r for r in doc["queue"].heap
                    if r[2] == appt["token"]), None)
        if row is None:
            raise ValueError("Appointment not found.")
        new_date = appt["appt_date"]
        if date:
            new_date, _ = validate_appt_datetime(date, None)
        new_time = appt["appt_time"]
        if time is not None:
            if time == "":
                new_time = None
            else:
                _, new_time = validate_appt_datetime(None, time)
        new_type = appt["appt_type"]
        if appt_type:
            new_type = str(appt_type).strip()
            if new_type not in APPOINTMENT_TYPES:
                raise ValueError(
                    "Type must be General, Follow-up or Emergency.")
        new_reason = appt["reason"] if reason is None else str(reason).strip()
        new_notes = appt["notes"] if notes is None else str(notes).strip()
        # ---- Step 11: a reschedule re-runs ALL the availability
        # checks (holiday, leave, working day/hours, break, and the
        # duration-aware double-booking guard) — but never against
        # the appointment itself. A reason/notes/type-only edit is
        # not a reschedule and skips the checks. An appointment with
        # no scheduled date (booked before Step 4) has no date to
        # check, so it skips them too.
        if (date or time is not None) and new_date is not None:
            block_reason = self.check_availability(
                doc["id"], new_date, new_time,
                exclude_token=appt["token"])
            if block_reason is not None:
                raise ValueError(block_reason)
        new_is_emg = new_type == "Emergency"
        # Same priority — rebuild the row in place (heap order only
        # depends on fields 0/1, so the heap stays valid). A priority
        # flip (Emergency <-> the others) changes field 0, so the
        # queue is re-ordered with heapify — the token stays the
        # same, so the bill and the status history (both keyed by
        # doctor + token) stay linked. Old rows (shorter than 14
        # fields) are padded out properly here.
        new_row = (
            1 if new_is_emg else 2, row[1], row[2], row[3], row[4],
            row[5],
            row[6] if len(row) > 6 else None,
            new_date, new_time, _row_status(row),
            row[10] if len(row) > 10 else None,
            new_type, new_reason, new_notes,
        )
        idx = next((i for i, r in enumerate(doc["queue"].heap)
                    if r[2] == appt["token"]), None)
        doc["queue"].heap[idx] = new_row
        if new_is_emg != (row[0] == 1):
            heapq.heapify(doc["queue"].heap)
        self._persist()
        # Step 12: a reschedule (date or time actually changed)
        # writes a notification naming the old and new slot. An edit
        # of only reason/notes/type is not a reschedule and notifies
        # nobody.
        if (new_date != appt["appt_date"]
                or new_time != appt["appt_time"]):
            old_when = (appt["appt_date"] or "") + (
                f" {appt['appt_time']}" if appt["appt_time"] else "")
            new_when = (new_date or "") + (
                f" {new_time}" if new_time else "")
            self.notifications.add(
                "reschedule", "Appointment rescheduled",
                f"{appt['apt_id'] or appt['token']} ({appt['token']}): "
                f"{appt['patient_name']} with {doc['name']} moved from "
                f"{old_when or 'no date'} to {new_when or 'no date'}.",
                apt_id=appt["apt_id"], doctor_id=doc["id"])
        return _public_appointment(doc, new_row)

    def appointments_to_csv(self, rows):
        """The given appointment dicts as a CSV string — stdlib csv only.

        One row per appointment, all columns. Opens in Excel.
        """
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Appointment ID", "Token", "Patient Name",
                         "Patient ID", "Doctor", "Department", "Date",
                         "Time", "Type", "Status", "Fee (Rs)", "Reason"])
        for a in rows:
            writer.writerow([a.get("apt_id") or "", a.get("token", ""),
                             a.get("patient_name", ""),
                             a.get("patient_id", ""),
                             a.get("doctor_name", ""),
                             a.get("department", ""),
                             a.get("appt_date") or "",
                             a.get("appt_time") or "",
                             a.get("appt_type", ""), a.get("status", ""),
                             a.get("fee", ""), a.get("reason", "")])
        return out.getvalue()

    def beds_menu(self):
        for b in self.bed_occupancy():
            print(f"  Bed {b['bed_no']} ({b['ward_name']}): "
                  f"{'Free' if b['free'] else f'Patient {b['patient_id']}'}")
        opt = input("  1. Assign  2. Free  3. Back: ").strip()
        if opt == "1":
            try:
                idx, pid = int(input("  Bed: ")) - 1, int(input("  Patient ID: "))
            except ValueError:
                print("  Bed and Patient ID must be numbers.")
                return
            if self.wards.ward_id_of_bed(idx + 1) is None:
                print(f"  Bed {idx + 1} does not exist.")
                return
            if 0 <= idx < len(self.beds) and self.beds[idx] == 0 \
                    and pid in self.patients_map:
                self.beds[idx] = pid
                self.undo_stack.push(("BED", idx, 0))
                self._persist()
                print("  Bed assigned.")
        elif opt == "2":
            try:
                idx = int(input("  Bed: ")) - 1
            except ValueError:
                print("  Bed must be a number.")
                return
            if self.wards.ward_id_of_bed(idx + 1) is None:
                print(f"  Bed {idx + 1} does not exist.")
                return
            if 0 <= idx < len(self.beds) and self.beds[idx] != 0:
                old_pid, self.beds[idx] = self.beds[idx], 0
                self.undo_stack.push(("BED", idx, old_pid))
                self._persist()
                print("  Bed freed.")

    def undo(self):
        act = self.undo_stack.pop()
        if not act:
            return print("  Nothing to undo.")
        kind = act[0]
        if kind == "ADD_PATIENT":
            self.patients_map.pop(act[1], None)
            self.patients_list = [p for p in self.patients_list if p["id"] != act[1]]
        elif kind == "ADD_NOTE" and self.patients_map.get(act[1]):
            p = self.patients_map[act[1]]
            p["notes"].remove_last()
            p["visits"] = max(0, p["visits"] - 1)
        elif kind == "BOOK_APPT":
            self.doctors_map[act[1]]["queue"].remove_token(act[2])
            if self.patients_map.get(act[3]):
                self.patients_map[act[3]]["visits"] = max(0, self.patients_map[act[3]]["visits"] - 1)
        elif kind == "BED":
            self.beds[act[1]] = act[2]
        self._persist()
        print(f"  Undid {kind}.")

    def pharmacy_menu(self):
        opt = input("  1. Add Token  2. Serve  3. View: ").strip()
        if opt == "1":
            self.pharmacy_q.enqueue(input("  Token or Name: ").strip())
            self._persist()
        elif opt == "2":
            print("  Served:", self.pharmacy_q.dequeue())
            self._persist()
        elif opt == "3":
            self.pharmacy_q.show()

    def shift_menu(self):
        opt = input("  1. View Shifts  2. Rotate Shift: ").strip()
        if opt == "1":
            self.shift_q.show()
        elif opt == "2":
            print("  Now on duty:", self.shift_q.rotate())
            self._persist()

    def dashboard(self):
        total = self.total_beds()
        free_beds = len(self.free_beds())
        waiting = sum(len(doc["queue"].heap) for doc in self.doctors_map.values())
        print(f"  Patients: {len(self.patients_map)} | Doctors: {len(self.doctors_map)} | Waiting: {waiting} | Free Beds: {free_beds}/{total}")

    # ------------------------------------------------ Step 3: billing
    def create_bill(self, patient_id, doctor_id, token):
        """Create a bill from a booked appointment. Returns the bill dict.

        The first line item is that appointment's consultation fee. Raises
        ValueError if the patient/doctor/token is wrong, the token
        belongs to another patient, or the token was already billed.
        Unlike the older print-style methods, this one RETURNS its result
        so the web server can use it too (see the refactor note in
        ideas.md).
        """
        doc = self.doctors_map.get(doctor_id.upper())
        if not doc:
            raise ValueError("Doctor not found.")
        pat = self.patients_map.get(patient_id)
        if not pat:
            raise ValueError("Patient not found.")
        row = next((r for r in doc["queue"].heap if r[2] == token), None)
        if row is None:
            raise ValueError(f"Token {token} not found for {doc['name']}.")
        if row[3] != patient_id:
            raise ValueError(f"Token {token} belongs to another patient.")
        return self.billing.create_bill(
            patient_id, pat["name"], doc["id"], doc["name"], token, row[5])

    def daily_report(self, date=None):
        """The daily report for ``date`` (today by default).

        Counts come from live data, not stored numbers: patients whose
        registration date is that day, appointments booked that day,
        money billed/collected that day (from bills), per-doctor
        appointments, bed occupancy, and unpaid bills overall.
        Appointments booked before Step 3 have no date and are not
        counted for any day — they still show in the waiting counts.
        """
        if date is None:
            date = datetime.date.today().isoformat()
        patients_today = sum(
            1 for p in self.patients_list if p.get("registered") == date)
        appointments_today = 0
        per_doctor = []
        for doc in self.doctors_map.values():
            today_rows = [r for r in doc["queue"].heap
                          if len(r) > 6 and r[6] == date]
            appointments_today += len(today_rows)
            per_doctor.append({
                "doctor_id": doc["id"], "name": doc["name"],
                "appointments_today": len(today_rows),
                "waiting": len(doc["queue"].heap),
            })
        money = self.billing.summary_for_date(date)
        occupied = sum(1 for b in self.bed_occupancy() if not b["free"])
        total = self.total_beds()
        return {
            "date": date,
            "patients_today": patients_today,
            "appointments_today": appointments_today,
            "billed_today": money["billed"],
            "collected_today": money["collected"],
            "bills_today": money["bills"],
            "paid_today": money["paid_count"],
            "unpaid_today": money["unpaid_count"],
            "unpaid_total": self.billing.unpaid_total(),
            "unpaid_count": len(self.billing.list_bills(status="Unpaid")),
            "beds_occupied": occupied,
            "beds_total": total,
            "beds_free": total - occupied,
            "per_doctor": per_doctor,
        }

    def dashboard_data(self, today=None):
        """Everything the Step 7 dashboard needs — from LIVE data only.

        No number here is a sample: the counts, the money, the monthly
        series, the department split, today's list and the activity
        feed all come from the patients, doctors, appointments, bills
        and status history actually stored. An empty hospital reports
        honest zeros. A monthly chart counts an appointment in the
        month it is scheduled for (or the month it was booked, when it
        has no scheduled date); rows with no date at all are left out
        of the chart but still count everywhere else.
        """
        if today is None:
            today = datetime.date.today().isoformat()
        year, month = int(today[:4]), int(today[5:7])

        rows = []  # (doctor dict, heap row) for every appointment
        for doc in self.doctors_map.values():
            for row in doc["queue"].heap:
                rows.append((doc, row))

        def _appt_month(row):
            d = (row[7] if len(row) > 7 else None) or \
                (row[6] if len(row) > 6 else None)
            return d[:7] if d else None  # "YYYY-MM"

        # ---- Monthly series: this year (Jan–Dec) + rolling last 12
        months_year = [f"{year}-{m:02d}" for m in range(1, 13)]
        counts_year = {m: 0 for m in months_year}
        rolling = []
        y, m = year, month
        for _ in range(12):
            rolling.append(f"{y}-{m:02d}")
            m -= 1
            if m == 0:
                m, y = 12, y - 1
        rolling.reverse()
        counts_roll = {m: 0 for m in rolling}
        for _, row in rows:
            key = _appt_month(row)
            if key in counts_year:
                counts_year[key] += 1
            if key in counts_roll:
                counts_roll[key] += 1
        month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                       "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        monthly_year = [
            {"label": month_names[int(k[5:7]) - 1],
             "count": counts_year[k]} for k in months_year]
        monthly_last12 = [
            {"label": f"{month_names[int(k[5:7]) - 1]} '{k[2:4]}",
             "count": counts_roll[k]} for k in rolling]

        # ---- Departments: appointments per doctor specialization.
        # Percents use largest-remainder rounding so they always
        # add to exactly 100 (plain round() gave 35+35+29 = 99).
        dept_counts = {}
        for doc, _row in rows:
            dept_counts[doc["spec"]] = dept_counts.get(doc["spec"], 0) + 1
        departments = []
        if rows:
            raw = [(name, 100 * c / len(rows))
                   for name, c in dept_counts.items()]
            floors = {name: int(v) for name, v in raw}
            rest = 100 - sum(floors.values())
            by_remainder = sorted(
                raw, key=lambda kv: (-(kv[1] - int(kv[1])),
                                     -dept_counts[kv[0]]))
            for name, _v in by_remainder[:rest]:
                floors[name] += 1
            departments = [
                {"name": name, "count": dept_counts[name],
                 "percent": floors[name]}
                for name in sorted(dept_counts,
                                   key=lambda n: -dept_counts[n])]

        # ---- Today's appointments (time, then Emergency-first)
        todays = self.appointments_for_date(today)
        for a in todays:
            a["department"] = self.doctors_map[a["doctor_id"]]["spec"]

        # ---- Money + pending items (the bell badge counts these)
        bills = self.billing.list_bills()
        total_revenue = sum(b["total"] for b in bills
                            if b["status"] == "Paid")
        pending_bills = [b for b in bills if b["status"] == "Unpaid"]
        pending_appts = []
        for doc, row in rows:
            a = _public_appointment(doc, row)
            if a["status"] == "Pending":
                pending_appts.append(a)

        # ---- Recent activities: status changes, registrations, bills,
        # bookings — newest first, latest 8. Items with only a date
        # sort as the START of that day, so a status change stamped
        # this morning still comes before a registration dated today
        # (whose exact time was never recorded), while anything from
        # yesterday still comes after anything dated today.
        activities = []
        for h in self.status_history.recent(10):
            appt = self.get_appointment(h["doctor_id"], h["token"])
            who = appt["patient_name"] if appt else h["token"]
            activities.append({
                "kind": "status",
                "text": f"Status changed: {h['token']} ({who}) — "
                        f"{h['old_status'] or '—'} → {h['new_status']} "
                        f"by {h['changed_by']}",
                "when": h["changed_at"], "sort": h["changed_at"],
            })
        for pat in sorted(self.patients_list, key=lambda p: p["id"],
                          reverse=True)[:5]:
            reg = pat.get("registered") or today
            activities.append({
                "kind": "patient",
                "text": f"Patient registered: {pat['name']} (#{pat['id']})",
                "when": reg, "sort": reg + "T00:00:00",
            })
        for b in sorted(bills, key=lambda b: b["id"], reverse=True)[:5]:
            activities.append({
                "kind": "bill",
                "text": f"Bill #{b['id']} — {b['patient_name']}: "
                        f"Rs {b['total']} ({b['status']})",
                "when": b["date"], "sort": b["date"] + "T00:00:00",
            })
        for doc, row in sorted(
                rows, key=lambda dr: ((dr[1][6] or ""), dr[1][2]),
                reverse=True)[:5]:
            a = _public_appointment(doc, row)
            booked = a["booked_date"] or today
            activities.append({
                "kind": "appointment",
                "text": f"Appointment booked: {a['patient_name']} with "
                        f"{a['doctor_name']} ({a['token']})",
                "when": booked, "sort": booked + "T00:00:00",
            })
        activities.sort(key=lambda x: x["sort"], reverse=True)
        activities = activities[:8]
        for a in activities:
            del a["sort"]

        return {
            "date": today,
            "total_patients": len(self.patients_map),
            "total_doctors": len(self.doctors_map),
            "todays_appointments": len(todays),
            "available_beds": len(self.free_beds()),
            "total_beds": self.total_beds(),
            "total_revenue": total_revenue,
            "pending_bills": len(pending_bills),
            "pending_bills_total": sum(b["total"]
                                       for b in pending_bills),
            "pending_appointments": len(pending_appts),
            "notification_count": len(pending_appts) + len(pending_bills),
            "monthly_year": monthly_year,
            "monthly_last12": monthly_last12,
            "departments": departments,
            "todays_list": todays,
            "activities": activities,
            "pending_items": {
                "appointments": [{
                    "token": a["token"], "doctor_id": a["doctor_id"],
                    "doctor_name": a["doctor_name"],
                    "patient_name": a["patient_name"],
                    "appt_date": a["appt_date"],
                    "appt_time": a["appt_time"],
                } for a in pending_appts[:10]],
                "bills": [{
                    "id": b["id"], "patient_name": b["patient_name"],
                    "total": b["total"],
                } for b in pending_bills[:10]],
            },
        }


def login_prompt(auth):
    """Ask for username/password until they are right.

    Returns the logged-in user dict {"username", "role", "doctor_id"},
    or None if the user quits (empty username). Wrong credentials just
    print a message and ask again — nothing is locked out.
    """
    print("\n  === Login ===")
    print(f"  (First run? Use {DEFAULT_ADMIN_USERNAME} / "
          f"{DEFAULT_ADMIN_PASSWORD} — change it after login.)")
    while True:
        username = input("  Username (empty to quit): ").strip()
        if not username:
            return None
        password = getpass.getpass("  Password: ")
        user = auth.authenticate(username, password)
        if user:
            print(f"  Logged in as {user['username']} ({user['role']}).")
            return user
        print("  Wrong username or password — try again.")


def users_menu(auth):
    """Admin only: add a user, list users, reset a password."""
    while True:
        print("\n  --- Users (Admin) ---")
        print("  1. List Users  2. Add User  3. Reset Password  4. Back")
        choice = input("  Choice: ").strip()
        if choice == "1":
            for u in auth.list_users():
                link = f" -> Doctor {u['doctor_id']}" if u["doctor_id"] else ""
                print(f"  {u['username']} | {u['role']}{link}")
        elif choice == "2":
            username = input("  New username: ").strip()
            password = getpass.getpass("  Password: ")
            role = input("  Role (Admin/Doctor/Receptionist): ").strip().title()
            doctor_id = ""
            if role == "Doctor":
                doctor_id = input("  Linked Doctor ID (e.g. D1, empty = all queues): ").strip()
            try:
                auth.create_user(username, password, role, doctor_id)
                print(f"  User {username} ({role}) created.")
            except ValueError as exc:
                print(f"  {exc}")
        elif choice == "3":
            username = input("  Username: ").strip()
            new_password = getpass.getpass("  New password: ")
            try:
                auth.reset_password(username, new_password)
                print(f"  Password reset for {username}.")
            except ValueError as exc:
                print(f"  {exc}")
        elif choice == "4":
            return
        else:
            print("  Invalid choice.")


def billing_menu(hosp, role):
    """Billing (Step 3): create bills from appointments, add charges,
    view/list bills, mark paid/unpaid, export CSV.

    Creating and changing bills needs Admin/Receptionist; every role may
    view bills and export the CSV (Doctor read-only).
    """
    can_edit = can(role, "manage_bills")
    while True:
        print("\n  --- Billing ---")
        print("  1. Create Bill (from appointment)")
        if can_edit:
            print("  2. Add Charge to Bill")
        print("  3. View Bill")
        print("  4. List Bills")
        if can_edit:
            print("  5. Mark Bill Paid / Unpaid")
        print("  6. Export Bills to CSV")
        print("  7. Back")
        choice = input("  Choice: ").strip()
        if choice == "1":
            if not can(role, "create_bill"):
                print("  Only Admin / Receptionist can create bills.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            try:
                bill = hosp.create_bill(
                    pid, input("  Doctor ID: ").strip(),
                    input("  Token (e.g. N-1): ").strip().upper())
            except ValueError as exc:
                print(f"  {exc}")
                continue
            print(f"  Bill #{bill['id']} created for {bill['patient_name']} — "
                  f"Total Rs {bill['total']} ({bill['status']}).")
        elif choice == "2":
            if not can_edit:
                print("  Only Admin / Receptionist can add charges.")
                continue
            try:
                bill_id = int(input("  Bill ID: "))
                amount = int(input("  Amount (Rs): "))
            except ValueError:
                print("  Bill ID and Amount must be numbers.")
                continue
            try:
                bill = hosp.billing.add_charge(
                    bill_id,
                    input("  Charge (e.g. Medicine — Paracetamol): ").strip(),
                    amount)
            except ValueError as exc:
                print(f"  {exc}")
                continue
            print(f"  Charge added. Bill #{bill['id']} total is now Rs {bill['total']}.")
        elif choice == "3":
            try:
                bill = hosp.billing.get_bill(int(input("  Bill ID: ")))
            except ValueError:
                print("  Bill ID must be a number.")
                continue
            if bill is None:
                print("  Bill not found.")
                continue
            _print_bill(bill)
        elif choice == "4":
            pid_raw = input("  Patient ID (empty = all bills): ").strip()
            try:
                pid = int(pid_raw) if pid_raw else None
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            bills = hosp.billing.list_bills(patient_id=pid)
            if not bills:
                print("  No bills yet.")
                continue
            for bill in bills:
                print(f"  #{bill['id']} | {bill['date']} | {bill['patient_name']} "
                      f"(#{bill['patient_id']}) | {bill['doctor_name']} {bill['token']} | "
                      f"Rs {bill['total']} | {bill['status']}")
        elif choice == "5":
            if not can_edit:
                print("  Only Admin / Receptionist can change bill status.")
                continue
            try:
                bill_id = int(input("  Bill ID: "))
            except ValueError:
                print("  Bill ID must be a number.")
                continue
            status = input("  Mark (P)aid or (U)npaid: ").strip().upper()
            try:
                bill = (hosp.billing.mark_paid(bill_id) if status == "P"
                        else hosp.billing.mark_unpaid(bill_id) if status == "U"
                        else None)
            except ValueError as exc:
                print(f"  {exc}")
                continue
            if bill is None:
                print("  Type P for Paid or U for Unpaid.")
                continue
            print(f"  Bill #{bill['id']} is now {bill['status']}.")
        elif choice == "6":
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "bills.csv")
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(hosp.billing.to_csv())
            print(f"  Bills exported to {path}")
        elif choice == "7":
            return
        else:
            print("  Invalid choice.")


def _print_bill(bill):
    """Print one bill with its line items (CLI view)."""
    print(f"  Bill #{bill['id']} | {bill['date']} | {bill['status']}")
    print(f"  Patient: {bill['patient_name']} (#{bill['patient_id']})")
    print(f"  Doctor: {bill['doctor_name']} | Token {bill['token']}")
    for item in bill["items"]:
        print(f"    - {item['label']}: Rs {item['amount']}")
    print(f"  Total: Rs {bill['total']}")


def notifications_menu(hosp, role, user):
    """Notifications (Step 12, menu 25): unread first, mark read.

    The bell on the dashboard shows the same list. A Doctor only
    ever sees their own queue's notifications plus hospital-wide
    ones; Admin and Receptionist see everything.
    """
    hosp.refresh_reminders()
    while True:
        unread = hosp.list_notifications(
            role=role, user_doctor_id=user.get("doctor_id"),
            unread_only=True)
        print(f"\n  --- Notifications ({len(unread)} unread) ---")
        rows = hosp.list_notifications(
            role=role, user_doctor_id=user.get("doctor_id"), limit=20)
        if not rows:
            print("  No notifications yet.")
            return
        for n in rows:
            mark = " " if n["is_read"] else "*"
            print(f"  [{mark}] #{n['id']} | {n['type']} | {n['title']} — "
                  f"{n['message']} ({n['created_at']})")
        print("  1. Mark one read  2. Mark all read  3. Back")
        opt = input("  Choice: ").strip()
        if opt == "1":
            try:
                nid = int(input("  Notification ID: ").strip())
            except ValueError:
                print("  ID must be a number.")
                continue
            if hosp.mark_notification_read(
                    nid, role=role,
                    user_doctor_id=user.get("doctor_id")):
                print("  Marked read.")
            else:
                print("  Notification not found.")
        elif opt == "2":
            count = hosp.mark_all_notifications_read(
                role=role, user_doctor_id=user.get("doctor_id"))
            print(f"  {count} notification(s) marked read.")
        elif opt == "3":
            return
        else:
            print("  Pick 1, 2 or 3.")


def reports_menu(hosp, role="Admin", user=None):
    """Reports: 1 = the Step 3 daily summary, 2 = Step 12 appointment
    analytics (daily / weekly / monthly + CSV/PDF export)."""
    print("  1. Daily summary  2. Appointment analytics")
    opt = input("  Choice: ").strip()
    if opt == "2":
        return _analytics_report_menu(hosp, role, user)
    return _daily_report_menu(hosp)


def _analytics_report_menu(hosp, role, user):
    """Appointment analytics (Step 12): pick a period and filters,
    see the figures, and optionally save them as CSV or PDF.

    A Doctor only ever sees their own queue's figures.
    """
    period = input("  Period (daily/weekly/monthly, empty = daily): ").strip().lower() or "daily"
    date = input("  Date (YYYY-MM-DD, empty = today): ").strip() or None
    doctor_filter = None
    if role == "Doctor" and user and user.get("doctor_id"):
        doctor_filter = user["doctor_id"]
        print(f"  Doctor: {doctor_filter} (your queue)")
    else:
        doctor_filter = input("  Doctor ID (empty = all doctors): ").strip().upper() or None
    dept = input("  Department (empty = all): ").strip() or None
    try:
        rep = hosp.appointment_report(
            period, date, doctor_id=doctor_filter, department=dept)
    except ValueError as exc:
        return print(f"  {exc}")
    print(f"\n  --- Appointments Report — {rep['period'].title()} "
          f"{rep['from']} to {rep['to']} ---")
    print(f"  Total appointments: {rep['total']}")
    print(f"  Completed: {rep['completed']} ({rep['completion_rate']}%)")
    print(f"  Cancelled: {rep['cancelled']} ({rep['cancellation_rate']}%)")
    print(f"  No Show: {rep['no_show']} ({rep['no_show_rate']}%)")
    print(f"  Revenue (Paid bills): Rs {rep['revenue']}")
    print(f"  Unpaid in period: Rs {rep['unpaid_total']}")
    print("  Per doctor:")
    for d in rep["per_doctor"]:
        print(f"    {d['name']} ({d['doctor_id']}): {d['appointments']} "
              f"appointments, {d['completed']} completed, "
              f"{d['cancelled']} cancelled, {d['no_show']} no-show")
    print("  Per department:")
    for d in rep["per_department"]:
        print(f"    {d['name']}: {d['appointments']} appointments, "
              f"{d['completed']} completed, {d['cancelled']} cancelled, "
              f"{d['no_show']} no-show")
    if rep["cancelled_list"]:
        print("  Cancelled:")
        for a in rep["cancelled_list"]:
            print(f"    {a.get('apt_id') or a['token']} | {a['patient_name']} | "
                  f"{a['doctor_name']} | {a['appt_date']} {a['appt_time'] or ''}")
    if rep["no_show_list"]:
        print("  No-show:")
        for a in rep["no_show_list"]:
            print(f"    {a.get('apt_id') or a['token']} | {a['patient_name']} | "
                  f"{a['doctor_name']} | {a['appt_date']} {a['appt_time'] or ''}")
    exp = input("  Export? (csv / pdf / empty = no): ").strip().lower()
    if exp not in ("csv", "pdf"):
        return
    name = input(f"  File name (empty = report-{rep['period']}-{rep['from']}.{exp}): ").strip()
    if not name:
        name = f"report-{rep['period']}-{rep['from']}.{exp}"
    try:
        if exp == "csv":
            with open(name, "w", encoding="utf-8") as f:
                f.write(hosp.report_to_csv(rep))
        else:
            with open(name, "wb") as f:
                f.write(report_pdf(rep))
        print(f"  Saved: {name}")
    except OSError as exc:
        print(f"  Could not save the file: {exc}")


def _daily_report_menu(hosp):
    """Daily report (Step 3): today by default, or any date you type."""
    date = input("  Date (YYYY-MM-DD, empty = today): ").strip()
    if not date:
        date = datetime.date.today().isoformat()
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        return print("  Date must look like 2026-11-27.")
    rep = hosp.daily_report(date)
    print(f"\n  --- Daily Report — {rep['date']} ---")
    print(f"  Patients registered today: {rep['patients_today']}")
    print(f"  Appointments booked today: {rep['appointments_today']}")
    print(f"  Billed today: Rs {rep['billed_today']} ({rep['bills_today']} bills)")
    print(f"  Collected today: Rs {rep['collected_today']} "
          f"({rep['paid_today']} paid, {rep['unpaid_today']} unpaid)")
    print(f"  Unpaid bills (all time): {rep['unpaid_count']} bills, "
          f"Rs {rep['unpaid_total']} owed")
    print(f"  Beds: {rep['beds_occupied']}/{rep['beds_total']} occupied")
    print("  Appointments per doctor:")
    for doc in rep["per_doctor"]:
        print(f"    {doc['name']} ({doc['doctor_id']}): "
              f"{doc['appointments_today']} today, {doc['waiting']} waiting")


def schedule_menu(hosp):
    """Appointments for a date (Step 4): today by default, or any date
    you type; one doctor or all of them. Sorted by time, then
    Emergency-first. Every role may view it."""
    date = input("  Date (YYYY-MM-DD, empty = today): ").strip()
    if not date:
        date = datetime.date.today().isoformat()
    doc_id = input("  Doctor ID (empty = all doctors): ").strip().upper()
    try:
        rows = hosp.appointments_for_date(date, doc_id or None)
    except ValueError as exc:
        return print(f"  {exc}")
    print(f"\n  --- Appointments — {date} ---")
    if not rows:
        return print("  No appointments on this date.")
    for row in rows:
        when = row["appt_time"] or "no fixed time"
        print(f"  {when} | {row['token']} | {row['patient_name']} "
              f"(#{row['patient_id']}) | {row['doctor_name']} | {row['status']}"
              f"{' [EMERGENCY]' if row['emergency'] else ''}")


def appointment_status_menu(hosp, role, user):
    """Change an appointment's status (Step 6) and show its history.

    Shows the current status and every recorded change (old -> new,
    who, when), then lets the user pick one of the seven statuses.
    Doctors may only move their OWN queue's appointments to Checked
    In, In Progress or Completed — Admin and Receptionist may set any
    status. The server enforces the same rules (403 otherwise).
    """
    doc_id = input("  Doctor ID: ").strip().upper()
    token = input("  Token (e.g. N-1): ").strip().upper()
    appt = hosp.get_appointment(doc_id, token)
    if appt is None:
        return print("  Appointment not found.")
    when = appt["appt_date"] or ""
    if appt["appt_time"]:
        when += f" {appt['appt_time']}"
    print(f"  {appt['token']} | {appt['patient_name']} "
          f"(#{appt['patient_id']}) with {appt['doctor_name']}"
          f"{' | ' + when if when else ''}"
          f" | Status: {appt['status']}")
    history = hosp.appointment_history(doc_id, token)
    if history:
        print("  History:")
        for h in history:
            old = h["old_status"] or "—"
            print(f"    {h['changed_at']} | {old} -> {h['new_status']} "
                  f"by {h['changed_by']}")
    else:
        print("  No status changes yet.")
    print("  Statuses:")
    for i, status in enumerate(APPOINTMENT_STATUSES, 1):
        print(f"    {i}. {status}")
    try:
        choice = int(input("  New status (number 1-7): ").strip())
        new_status = APPOINTMENT_STATUSES[choice - 1]
    except (ValueError, IndexError):
        return print("  Pick a number 1-7.")
    try:
        updated = hosp.update_status(
            doc_id, token, new_status, changed_by=user["username"],
            role=role, user_doctor_id=user.get("doctor_id"))
    except (ValueError, PermissionError) as exc:
        return print(f"  {exc}")
    print(f"  Status updated: {token} is now {updated['status']}.")


def appointments_table_menu(hosp, role, user):
    """All Appointments (Step 9, menu 21): the appointments table on
    the command line — search + filters, paged 10 at a time, then
    pick one by Appointment ID for the full details, edit/reschedule
    or cancel. Doctors only ever see their own queue; only
    Admin/Receptionist may edit or cancel."""
    doctor_filter = None
    if role == "Doctor" and user.get("doctor_id"):
        doctor_filter = user["doctor_id"]
    print("\n  --- All Appointments ---")
    search = input("  Search (patient name / APT ID / token, empty = all): ").strip() or None
    date = input("  Date (YYYY-MM-DD, empty = all dates): ").strip() or None
    if doctor_filter:
        doc_id = doctor_filter
        print(f"  Doctor: {doctor_filter} (your queue)")
    else:
        doc_id = input("  Doctor ID (empty = all doctors): ").strip().upper() or None
    dept = input("  Department (empty = all): ").strip() or None
    status = input("  Status (empty = all): ").strip() or None
    sort = input("  Sort by (date/time/patient_name/doctor_name/status, empty = date): ").strip() or "date"
    page = 1
    while True:
        try:
            result = hosp.list_appointments(
                search=search, date=date, doctor_id=doc_id,
                department=dept, status=status, sort=sort,
                page=page, per_page=10)
        except ValueError as exc:
            return print(f"  {exc}")
        rows = result["appointments"]
        print(f"\n  --- Appointments — page {result['page']} of {result['pages']} ({result['total']} total) ---")
        if not rows:
            print("  No appointments match.")
        for a in rows:
            when = (a["appt_date"] or "no date") \
                + (f" {a['appt_time']}" if a["appt_time"] else "")
            print(f"  {a['apt_id'] or '—':8} | {a['patient_name']} (#{a['patient_id']}) | "
                  f"{a['doctor_name']} ({a['department']}) | {when} | "
                  f"{a['appt_type']} | {a['status']}")
        choice = input("  [N]ext page / [P]revious / APT ID to open / [Enter] back: ").strip()
        if not choice:
            return
        if choice.upper() == "N":
            if page < result["pages"]:
                page += 1
            else:
                print("  Already on the last page.")
            continue
        if choice.upper() == "P":
            if page > 1:
                page -= 1
            else:
                print("  Already on the first page.")
            continue
        _appointment_detail_menu(hosp, role, user, choice)


def calendar_menu(hosp, role, user):
    """Appointment Calendar (Step 10, menu 22): a month grid with
    appointment counts per day, then pick a day to see that day's
    appointments time-ordered (with status), then pick one by
    Appointment ID for the full details (Step 9 flow). Doctors only
    ever see their own queue; the doctor/department filters work
    the same as the table's."""
    doctor_filter = None
    if role == "Doctor" and user.get("doctor_id"):
        doctor_filter = user["doctor_id"]
    print("\n  --- Appointment Calendar ---")
    month_raw = input("  Month (YYYY-MM, empty = this month): ").strip()
    if month_raw:
        try:
            year, month = (int(x) for x in month_raw.split("-", 1))
            first = datetime.date(year, month, 1)
        except (ValueError, TypeError):
            return print("  Month must look like YYYY-MM (e.g. 2026-11).")
    else:
        today = datetime.date.today()
        first = datetime.date(today.year, today.month, 1)
    if doctor_filter:
        doc_id = doctor_filter
        print(f"  Doctor: {doctor_filter} (your queue)")
    else:
        doc_id = input("  Doctor ID (empty = all doctors): ").strip().upper() or None
    dept = input("  Department (empty = all): ").strip() or None
    if first.month == 12:
        next_first = datetime.date(first.year + 1, 1, 1)
    else:
        next_first = datetime.date(first.year, first.month + 1, 1)
    last = next_first - datetime.timedelta(days=1)
    try:
        rows = hosp.calendar_appointments(
            first.isoformat(), last.isoformat(),
            doctor_id=doc_id, department=dept)
    except ValueError as exc:
        return print(f"  {exc}")
    counts = {}
    for a in rows:
        counts[a["appt_date"]] = counts.get(a["appt_date"], 0) + 1
    today = datetime.date.today()
    print(f"\n  --- {first.strftime('%B %Y')} ({len(rows)} appointment"
          f"{'s' if len(rows) != 1 else ''}) ---")
    print("  " + "".join(f"{w:<7}" for w in
                         ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")))
    cells = ["       "] * first.weekday()  # Monday-first grid
    for day in range(1, last.day + 1):
        d = datetime.date(first.year, first.month, day)
        n = counts.get(d.isoformat(), 0)
        mark = "*" if d == today else " "
        cells.append(f"{day:2}{mark}" + (f"({n}) " if n else "    "))
    while len(cells) % 7:
        cells.append("       ")
    for i in range(0, len(cells), 7):
        print("  " + "".join(cells[i:i + 7]))
    print("  * = today. A number in brackets is that day's appointments.")
    while True:
        choice = input("  Day number to open (empty = back): ").strip()
        if not choice:
            return
        try:
            picked = datetime.date(first.year, first.month, int(choice))
        except ValueError:
            print("  Pick a day in this month.")
            continue
        day_rows = hosp.appointments_for_date(picked.isoformat(), doc_id)
        if dept:
            day_rows = [a for a in day_rows if a["department"] == dept]
        print(f"\n  --- {picked.isoformat()} "
              f"({len(day_rows)} appointment"
              f"{'s' if len(day_rows) != 1 else ''}) ---")
        if not day_rows:
            print("  No appointments on this date.")
            continue
        for a in day_rows:
            when = a["appt_time"] or "no fixed time"
            print(f"  {when} | {a['apt_id'] or '—'} ({a['token']}) | "
                  f"{a['patient_name']} (#{a['patient_id']}) | "
                  f"{a['doctor_name']} | {a['appt_type']} | {a['status']}")
        ref = input("  APT ID to open (empty = back to the month): ").strip()
        if not ref:
            continue
        _appointment_detail_menu(hosp, role, user, ref)


def availability_menu(hosp, role, user):
    """Doctor Availability (Step 11, menu 23): a doctor's working
    pattern and their slots for a date; Admin sets or clears it. A
    Doctor only ever sees their own availability."""
    doctor_filter = None
    if role == "Doctor" and user.get("doctor_id"):
        doctor_filter = user["doctor_id"]
    if doctor_filter:
        doc_id = doctor_filter
        print(f"  Doctor: {doctor_filter} (your availability)")
    else:
        if not hosp.doctors_map:
            return print("  No doctors yet — ask Admin to add one first.")
        for doc in hosp.doctors_map.values():
            print(f"  {doc['id']} | {doc['name']} | {doc['spec']}")
        doc_id = input("  Doctor ID: ").strip().upper()
        if doc_id not in hosp.doctors_map:
            return print("  Doctor not found.")
    doc = hosp.doctors_map[doc_id]
    avail = hosp.get_doctor_availability(doc_id)
    if avail is None:
        print(f"  {doc['name']} — no availability set yet "
              "(any time is allowed).")
    else:
        print(f"  {doc['name']} — {', '.join(avail['working_days'])}, "
              f"{avail['start_time']}–{avail['end_time']}, "
              f"{avail['duration_minutes']} min per appointment")
        if avail["breaks"]:
            print("  Breaks: " + ", ".join(
                f"{bs}–{be}" for bs, be in avail["breaks"]))
        else:
            print("  Breaks: none")
    date = input("  Show slots for date (YYYY-MM-DD, empty = today): ").strip() or None
    try:
        slots = hosp.availability_slots(doc_id, date)
    except ValueError as exc:
        return print(f"  {exc}")
    if slots["availability"] is None:
        print("  No availability set — slots are not listed; any time is allowed.")
    elif slots["unavailable_reason"]:
        print(f"  {slots['unavailable_reason']}")
    else:
        print(f"  Slots on {slots['date']}:")
        if not slots["slots"]:
            print("    (no slots)")
        for s in slots["slots"]:
            tag = "free" if s["available"] else f"booked ({s['token']})"
            print(f"    {s['time']} — {tag}")
    if role != "Admin":
        return print("  Only Admin can change availability.")
    choice = input("  [S]et availability / [C]lear availability / [Enter] back: ").strip().upper()
    if choice == "C":
        if hosp.clear_doctor_availability(doc_id, role=role):
            print("  Availability cleared — any time is allowed again.")
        else:
            print("  No availability was set.")
        return
    if choice != "S":
        return
    days_raw = input("  Working days (e.g. Mon,Tue,Wed,Thu,Fri): ").strip()
    working_days = [d.strip() for d in days_raw.split(",") if d.strip()]
    start = input("  Working hours start (HH:MM, e.g. 09:00): ").strip()
    end = input("  Working hours end (HH:MM, e.g. 17:00): ").strip()
    try:
        duration = int(input("  Consultation duration in minutes (e.g. 30): ").strip())
    except ValueError:
        return print("  Duration must be a whole number of minutes.")
    breaks_raw = input("  Breaks (e.g. 13:00-14:00,16:00-16:15 — empty = none): ").strip()
    breaks = [b.strip() for b in breaks_raw.split(",") if b.strip()] \
        if breaks_raw else []
    try:
        record = hosp.set_doctor_availability(
            doc_id, working_days, start, end, duration, breaks, role=role)
    except (ValueError, PermissionError) as exc:
        return print(f"  {exc}")
    print(f"  Availability saved for {doc['name']}: "
          f"{', '.join(record['working_days'])}, "
          f"{record['start_time']}–{record['end_time']}, "
          f"{record['duration_minutes']} min.")


def _leave_menu(hosp, role, user):
    """Doctor leave: list, add, delete. A Doctor only ever touches
    their OWN leave; everyone may view."""
    doctor_filter = None
    if role == "Doctor" and user.get("doctor_id"):
        doctor_filter = user["doctor_id"]
    if doctor_filter:
        doc_id = doctor_filter
        print(f"  Doctor: {doctor_filter} (your leave)")
    else:
        if not hosp.doctors_map:
            return print("  No doctors yet.")
        doc_id = input("  Doctor ID: ").strip().upper()
        if doc_id not in hosp.doctors_map:
            return print("  Doctor not found.")
    leaves = hosp.list_doctor_leaves(
        doc_id, role=role, user_doctor_id=user.get("doctor_id"))
    if not leaves:
        print("  No leave recorded for this doctor.")
    for lv in leaves:
        print(f"  #{lv['id']} | {lv['start_date']} to {lv['end_date']}"
              + (f" | {lv['reason']}" if lv["reason"] else ""))
    choice = input("  [A]dd leave  [D]elete leave  [Enter] back: ").strip().upper()
    if choice == "A":
        if role not in ("Admin", "Doctor"):
            return print("  Only Admin or the doctor themself can add leave.")
        start = input("  Leave from (YYYY-MM-DD): ").strip()
        end = input("  Leave to (YYYY-MM-DD): ").strip()
        reason = input("  Reason (optional): ").strip()
        try:
            row = hosp.add_doctor_leave(
                doc_id, start, end, reason, role=role,
                user_doctor_id=user.get("doctor_id"))
        except (ValueError, PermissionError) as exc:
            return print(f"  {exc}")
        print(f"  Leave #{row['id']} added: "
              f"{row['start_date']} to {row['end_date']}.")
    elif choice == "D":
        if role not in ("Admin", "Doctor"):
            return print("  Only Admin or the doctor themself can delete leave.")
        try:
            leave_id = int(input("  Leave ID to delete: ").strip())
        except ValueError:
            return print("  Leave ID must be a number.")
        try:
            hosp.delete_doctor_leave(
                leave_id, role=role, user_doctor_id=user.get("doctor_id"))
        except (ValueError, PermissionError) as exc:
            return print(f"  {exc}")
        print("  Leave deleted.")
    elif choice == "":
        return
    else:
        print("  Pick A, D or Enter.")


def _holidays_menu(hosp, role):
    """Hospital holidays: list, add, delete. Holidays are Admin only
    to change; everyone may view."""
    holidays = hosp.list_holidays()
    if not holidays:
        print("  No holidays recorded.")
    for h in holidays:
        print(f"  #{h['id']} | {h['date']} — {h['name']}")
    choice = input("  [A]dd holiday  [D]elete holiday  [Enter] back: ").strip().upper()
    if choice == "A":
        if role != "Admin":
            return print("  Only Admin can add holidays.")
        date = input("  Holiday date (YYYY-MM-DD): ").strip()
        name = input("  Holiday name (e.g. Eid-ul-Fitr): ").strip()
        try:
            row = hosp.add_holiday(date, name, role=role)
        except (ValueError, PermissionError) as exc:
            return print(f"  {exc}")
        print(f"  Holiday #{row['id']} added: {row['date']} — {row['name']}.")
    elif choice == "D":
        if role != "Admin":
            return print("  Only Admin can delete holidays.")
        try:
            holiday_id = int(input("  Holiday ID to delete: ").strip())
        except ValueError:
            return print("  Holiday ID must be a number.")
        try:
            hosp.delete_holiday(holiday_id, role=role)
        except (ValueError, PermissionError) as exc:
            return print(f"  {exc}")
        print("  Holiday deleted.")
    elif choice == "":
        return
    else:
        print("  Pick A, D or Enter.")


def leave_holidays_menu(hosp, role, user):
    """Doctor leave + hospital holidays (Step 11, menu 24)."""
    print("\n  --- Leave & Holidays ---")
    print("  1. Doctor Leave")
    print("  2. Hospital Holidays")
    choice = input("  Pick (1-2, empty = back): ").strip()
    if choice == "1":
        _leave_menu(hosp, role, user)
    elif choice == "2":
        _holidays_menu(hosp, role)
    elif choice == "":
        return
    else:
        print("  Pick 1 or 2.")


def _appointment_detail_menu(hosp, role, user, apt_ref):
    """Full details for one appointment (Step 9) — everything the
    details page shows, plus edit/reschedule and cancel for
    Admin/Receptionist. Returns when the user goes back."""
    detail = hosp.appointment_detail(apt_ref)
    if detail is None:
        return print("  Appointment not found.")
    a, pat, doc, pay = (detail["appointment"], detail["patient"],
                        detail["doctor"], detail["payment"])
    if role == "Doctor" and user.get("doctor_id") \
            and user["doctor_id"].upper() != a["doctor_id"]:
        return print("  Doctors can only view appointments in their own queue.")
    print(f"\n  --- Appointment {a['apt_id'] or a['token']} ---")
    print(f"  Patient: {pat['name']} (#{pat['id']}) | Age {pat.get('age')} | {pat.get('problem') or ''}")
    if pat.get("father_name") or pat.get("phone") or pat.get("gender"):
        print(f"  Father: {pat.get('father_name') or '—'} | Phone: {pat.get('phone') or '—'} | Gender: {pat.get('gender') or '—'}")
    print(f"  Doctor: {doc['name']} ({doc['spec']}) | Fee Rs {doc['fee']}")
    when = (a["appt_date"] or "no date") \
        + (f" {a['appt_time']}" if a["appt_time"] else "")
    print(f"  When: {when} | Type: {a['appt_type']} | Status: {a['status']}")
    print(f"  Reason: {a['reason'] or '—'} | Notes: {a['notes'] or '—'}")
    print(f"  Booked: {a['booked_date'] or '—'} | Token: {a['token']}")
    if pay["billed"]:
        print(f"  Payment: Bill #{pay['bill_id']} — Rs {pay['total']} ({pay['status']})")
    else:
        print("  Payment: Not billed yet.")
    history = detail["history"]
    if history:
        print("  History:")
        for h in history:
            print(f"    {h['changed_at']} | {h['old_status'] or '—'} -> {h['new_status']} by {h['changed_by']}")
    else:
        print("  No status changes yet.")
    can_edit = role in ("Admin", "Receptionist")
    while True:
        prompt = "  [B]ack" if not can_edit \
            else "  [E]dit / Reschedule  [C]ancel appointment  [B]ack"
        choice = input(prompt + ": ").strip().upper()
        if choice in ("B", ""):
            return
        if not can_edit:
            print("  Only Admin / Receptionist can edit or cancel.")
            continue
        if choice == "E":
            date_raw = input(f"  New date [{a['appt_date']}] (Enter = keep): ").strip()
            time_raw = input(f"  New time [{a['appt_time'] or 'no fixed time'}] (Enter = keep, 'none' = no fixed time): ").strip()
            type_raw = input(f"  New type [{a['appt_type']}] (General/Follow-up/Emergency, Enter = keep): ").strip()
            reason = input(f"  New reason [{a['reason']}] (Enter = keep): ").strip()
            notes = input(f"  New notes [{a['notes']}] (Enter = keep): ").strip()
            kwargs = {}
            if date_raw:
                kwargs["date"] = date_raw
            if time_raw:
                kwargs["time"] = "" if time_raw.lower() == "none" else time_raw
            if type_raw:
                kwargs["appt_type"] = type_raw.title()
            if reason:
                kwargs["reason"] = reason
            if notes:
                kwargs["notes"] = notes
            if not kwargs:
                print("  Nothing changed.")
                continue
            try:
                updated = hosp.edit_appointment(
                    a["apt_id"] or f"{a['doctor_id']}:{a['token']}",
                    role=role, **kwargs)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Updated: {updated['apt_id']} ({updated['token']}) | "
                  f"{updated['appt_date']}"
                  f"{(' ' + updated['appt_time']) if updated['appt_time'] else ''} | "
                  f"{updated['appt_type']} | {updated['status']}")
            detail = hosp.appointment_detail(
                updated["apt_id"] or f"{updated['doctor_id']}:{updated['token']}")
            a = detail["appointment"]
            continue
        if choice == "C":
            if input("  Cancel this appointment? Type YES to confirm: ").strip().upper() != "YES":
                print("  Not cancelled.")
                continue
            try:
                updated = hosp.update_status(
                    a["doctor_id"], a["token"], "Cancelled",
                    changed_by=user["username"], role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Cancelled: {updated['token']} is now {updated['status']}.")
            return
        print("  Pick E, C or B.")


def book_appointment_menu(hosp):
    """Book Appointment (Step 8, menu 6): the full booking form on the
    command line — search an existing patient (ID / name / phone) or
    register a new one inline, pick department then doctor, see that
    doctor's booked times for the day, then date/time/type/reason/
    notes/status. A confirmation summary is shown before booking, and
    after booking the user is offered a bill for the appointment
    (Step 3 flow — only when they ask, never automatic).
    """
    print("\n  --- Book Appointment ---")
    # ---- 1. Patient: search, or register a new one inline
    print("  1. Patient")
    query = input("  Search patient by ID / name / phone (empty = new patient): ").strip()
    pat = None
    if query:
        matches = hosp.search_patients(query)
        if not matches:
            print("  No patient found — register a new patient below.")
        else:
            for i, p in enumerate(matches, 1):
                print(f"    {i}. ID {p['id']} | {p['name']} | Age {p['age']} | {p['problem']}"
                      + (f" | {p['phone']}" if p.get("phone") else ""))
            try:
                pick = int(input("  Pick a patient (number, 0 = new patient): ").strip())
            except ValueError:
                return print("  Pick a number.")
            if pick == 0:
                pass
            elif 1 <= pick <= len(matches):
                pat = hosp.patients_map[matches[pick - 1]["id"]]
            else:
                return print("  Pick a number from the list.")
    if pat is None:
        pid = hosp.next_patient_id()
        print(f"  New patient — ID will be {pid}.")
        name = input("  Full Name: ").strip()
        try:
            age = int(input("  Age: ").strip())
        except ValueError:
            return print("  Age must be a number.")
        problem = input("  Problem / Symptoms: ").strip()
        father_name = input("  Father Name (optional): ").strip()
        phone = input("  Phone (optional): ").strip()
        gender = input("  Gender (Male/Female/Other, optional): ").strip()
        try:
            name, age, problem = validate_patient_details(name, age, problem)
            phone = validate_phone(phone)
            gender = validate_gender(gender)
        except ValueError as exc:
            return print(f"  {exc}")
        hosp.add_patient(pid, name, age, problem, father_name=father_name,
                         phone=phone, gender=gender)
        pat = hosp.patients_map[pid]
        print(f"  Patient {name} (#{pid}) registered.")
    # ---- 2. Department, then doctor
    print("  2. Doctor")
    depts = hosp.departments()
    if not depts:
        return print("  No doctors yet — ask Admin to add one first.")
    for i, dept in enumerate(depts, 1):
        print(f"    {i}. {dept}")
    try:
        pick = int(input("  Pick a department (number): ").strip())
        dept = depts[pick - 1]
    except (ValueError, IndexError):
        return print("  Pick a number from the list.")
    docs = hosp.doctors_in_department(dept)
    for i, doc in enumerate(docs, 1):
        print(f"    {i}. {doc['id']} | {doc['name']} | Fee Rs {doc['fee']}")
    try:
        pick = int(input("  Pick a doctor (number): ").strip())
        doc = docs[pick - 1]
    except (ValueError, IndexError):
        return print("  Pick a number from the list.")
    # ---- 3. Date, then that doctor's booked times, then time
    print(f"  3. Date & Time — {doc['name']} ({doc['spec']}), Fee Rs {doc['fee']}")
    date_raw = input("  Date (YYYY-MM-DD, empty = today): ").strip() or None
    try:
        appt_date, _ = validate_appt_datetime(date_raw, None)
    except ValueError as exc:
        return print(f"  {exc}")
    try:
        booked = hosp.doctor_booked_times(doc["id"], appt_date)
    except ValueError as exc:
        return print(f"  {exc}")
    if booked:
        print(f"  Already booked on {appt_date}:")
        for b in booked:
            tag = "TAKEN" if b["status"] not in _INACTIVE_STATUSES else "free again"
            print(f"    {b['time']} | {b['token']} ({b['patient_name']}) | {b['status']} — {tag}")
    else:
        print(f"  Nothing booked on {appt_date} yet — all times free.")
    # Step 11: the doctor's available slots for the day (working
    # hours minus breaks, in consultation-duration steps) — or the
    # plain reason when there are none (holiday, leave, not a
    # working day), or the note that no availability is set yet and
    # any time is allowed.
    try:
        slots = hosp.availability_slots(doc["id"], appt_date)
    except ValueError as exc:
        return print(f"  {exc}")
    if slots["availability"] is None:
        print("  No availability set for this doctor yet — any time is allowed.")
    elif slots["unavailable_reason"]:
        print(f"  {slots['unavailable_reason']}")
    else:
        free = [s["time"] for s in slots["slots"] if s["available"]]
        taken = [s["time"] for s in slots["slots"] if not s["available"]]
        print(f"  Available slots on {appt_date}: "
              f"{', '.join(free) if free else 'none'}")
        if taken:
            print(f"  Already booked: {', '.join(taken)}")
    appt_time = input("  Time (HH:MM, empty = no fixed time): ").strip() or None
    # ---- 4. Type, reason, notes, status
    print("  4. Appointment details")
    print("  Type: 1. General  2. Follow-up  3. Emergency (E- token, first in queue)")
    type_raw = input("  Pick a type (1-3, empty = General): ").strip()
    appt_type = {"1": "General", "2": "Follow-up",
                 "3": "Emergency"}.get(type_raw or "1")
    if appt_type is None:
        return print("  Pick 1, 2 or 3.")
    reason = input("  Reason for Visit: ").strip()
    notes = input("  Additional Notes (optional): ").strip()
    status_raw = input("  Status (Pending / Confirmed, empty = Pending): ").strip().title()
    status = status_raw if status_raw in BOOKING_STATUSES else "Pending"
    # ---- 5. Confirm, then book
    print("\n  --- Confirm ---")
    print(f"  Patient: {pat['name']} (#{pat['id']})")
    print(f"  Doctor: {doc['name']} ({doc['spec']}) — Fee Rs {doc['fee']}")
    print(f"  When: {appt_date}"
          + (f" {appt_time}" if appt_time else " (no fixed time)"))
    print(f"  Type: {appt_type} | Status: {status}")
    if reason:
        print(f"  Reason: {reason}")
    if input("  Book this appointment? (Y/N): ").strip().upper() != "Y":
        return print("  Cancelled — nothing booked.")
    token = hosp.book_appointment(doc["id"], pat["id"], False, appt_date,
                                  appt_time, appt_type=appt_type,
                                  reason=reason, notes=notes, status=status)
    if token is None:
        return print("  Booking failed — see the message above.")
    appt = hosp.get_appointment(doc["id"], token)
    print(f"  Booked! Appointment ID {appt['apt_id']} — Token {token} "
          f"— Fee Rs {doc['fee']} — {status}")
    # ---- 6. Offer the bill (Step 3 flow — only when the user asks)
    if input("  Generate a bill for this appointment now? (Y/N): ").strip().upper() == "Y":
        try:
            bill = hosp.create_bill(pat["id"], doc["id"], token)
        except ValueError as exc:
            return print(f"  {exc}")
        print(f"  Bill #{bill['id']} created — Total Rs {bill['total']} (Unpaid).")


def add_patient_menu(hosp):
    """Add Patient (menu 1, Step 8): ID + name + age + problem, plus
    the optional Father Name, Phone and Gender. Step 20: Blood Group
    and an emergency contact name + phone are optional too."""
    try:
        pid = int(input("ID: "))
    except ValueError:
        return print("  ID must be a number.")
    name = input("Name: ").strip()
    try:
        age = int(input("Age: "))
    except ValueError:
        return print("  Age must be a number.")
    problem = input("Problem: ").strip()
    father_name = input("Father Name (optional): ").strip()
    phone = input("Phone (optional): ").strip()
    gender = input("Gender (Male/Female/Other, optional): ").strip()
    blood_group = input(
        "Blood Group (A+/A-/B+/B-/AB+/AB-/O+/O-, optional): ").strip()
    emergency_contact_name = input(
        "Emergency Contact Name (optional): ").strip()
    emergency_contact_phone = input(
        "Emergency Contact Phone (optional): ").strip()
    try:
        name, age, problem = validate_patient_details(name, age, problem)
        phone = validate_phone(phone)
        gender = validate_gender(gender)
        blood_group = validate_blood_group(blood_group)
    except ValueError as exc:
        return print(f"  {exc}")
    hosp.add_patient(pid, name, age, problem, father_name=father_name,
                     phone=phone, gender=gender,
                     blood_group=blood_group,
                     emergency_contact_name=emergency_contact_name,
                     emergency_contact_phone=emergency_contact_phone)


def find_patient_menu(hosp):
    """Find a patient — by ID (binary search) or by name / phone / ID
    (Step 8: one search matches all three)."""
    opt = input("  1. By ID  2. Search (name / phone / ID): ").strip()
    if opt == "1":
        try:
            pid = int(input("  ID: "))
        except ValueError:
            return print("  ID must be a number.")
        hosp.find_patient(pid)
    elif opt == "2":
        query = input("  Search (name, phone or ID): ").strip()
        matches = hosp.search_patients(query)
        if not matches:
            return print("  No patient found.")
        for p in matches:
            print(f"  ID {p['id']} | {p['name']} | Age {p['age']} | "
                  f"{p['problem']} | Visits: {p['visits']}"
                  + (f" | {p['phone']}" if p.get("phone") else ""))
    else:
        print("  Invalid choice.")


def edit_patient_menu(hosp):
    """Edit a patient (Step 5): change name, age and/or problem.
    The ID never changes; Enter keeps the current value.
    Step 8: Father Name, Phone and Gender can be changed the same way.
    """
    try:
        pid = int(input("  Patient ID to edit: "))
    except ValueError:
        return print("  Patient ID must be a number.")
    pat = hosp.patients_map.get(pid)
    if pat is None:
        return print("  Patient not found.")
    print(f"  Editing {pat['name']} (#{pid}) — press Enter to keep a value.")
    name = input(f"  New name [{pat['name']}]: ").strip() or None
    age_raw = input(f"  New age [{pat['age']}]: ").strip()
    problem = input(f"  New problem [{pat['problem']}]: ").strip() or None
    father_name = input(f"  New father name [{pat.get('father_name') or ''}]: ").strip() or None
    phone = input(f"  New phone [{pat.get('phone') or ''}]: ").strip() or None
    gender = input(f"  New gender [{pat.get('gender') or ''}]: ").strip() or None
    blood_group = input(f"  New blood group [{pat.get('blood_group') or ''}]: ").strip() or None
    emergency_contact_name = input(f"  New emergency contact name [{pat.get('emergency_contact_name') or ''}]: ").strip() or None
    emergency_contact_phone = input(f"  New emergency contact phone [{pat.get('emergency_contact_phone') or ''}]: ").strip() or None
    age = None
    if age_raw:
        try:
            age = int(age_raw)
        except ValueError:
            return print("  Age must be a number.")
    try:
        updated = hosp.edit_patient(pid, name=name, age=age, problem=problem,
                                    father_name=father_name, phone=phone,
                                    gender=gender,
                                    blood_group=blood_group,
                                    emergency_contact_name=emergency_contact_name,
                                    emergency_contact_phone=emergency_contact_phone)
    except ValueError as exc:
        return print(f"  {exc}")
    print(f"  Updated: ID {updated['id']} | {updated['name']} | "
          f"Age {updated['age']} | {updated['problem']}"
          + (f" | Phone {updated['phone']}" if updated.get("phone") else "")
          + (f" | Blood Group {updated['blood_group']}" if updated.get("blood_group") else ""))


def delete_patient_menu(hosp):
    """Delete a patient (Step 5, Admin only) — with a confirmation step.

    Shows exactly what will go away (notes, queued appointments, beds)
    and only deletes when the user types YES. Bills are kept.
    """
    try:
        pid = int(input("  Patient ID to delete: "))
    except ValueError:
        return print("  Patient ID must be a number.")
    pat = hosp.patients_map.get(pid)
    if pat is None:
        return print("  Patient not found.")
    tokens = []
    for doc in hosp.doctors_map.values():
        tokens += [f"{doc['id']} {row[2]}" for row in doc["queue"].heap
                   if row[3] == pid]
    beds = [i + 1 for i, b in enumerate(hosp.beds) if b == pid]
    notes = _public_patient(pat)["notes"]
    print(f"  Delete {pat['name']} (#{pid})? This removes:")
    print(f"    - the patient record and {len(notes)} note(s)")
    print(f"    - {len(tokens)} queued appointment(s)"
          + (f": {', '.join(tokens)}" if tokens else ""))
    if beds:
        print(f"    - bed(s) {', '.join(map(str, beds))} will be freed")
    print("    - bills for this patient are KEPT (financial records).")
    if input("  Type YES to confirm: ").strip().upper() != "YES":
        return print("  Cancelled — patient NOT deleted.")
    removed = hosp.delete_patient(pid)
    print(f"  Patient {removed['name']} (#{pid}) deleted.")


def _print_lab_order(order):
    """Print one lab order (CLI view) — test, patient, doctor, date,
    price, status, and the result with its Normal / High / Low flag
    when one was entered."""
    print(f"  --- Lab Order #{order['id']} | {order['date']} | {order['status']} ---")
    print(f"  City Care Hospital")
    print(f"  Patient: {order['patient_name']} (#{order['patient_id']})")
    print(f"  Doctor: {order['doctor_name']} ({order['doctor_id']})"
          + (f" | Appointment {order['apt_id']}" if order.get("apt_id") else ""))
    print(f"  Test: {order['test_name']} ({order['category']})"
          f" — Rs {order['price']}"
          + (f" | Normal range: {order['normal_range']}"
             if order.get("normal_range") else ""))
    print(f"  Ordered: {order['ordered_at']} by {order.get('ordered_by') or '—'}")
    if order.get("collected_at"):
        print(f"  Sample collected: {order['collected_at']} by "
              f"{order.get('collected_by') or '—'}")
    if order["status"] == "Completed":
        flag = f" [{order['flag']}]" if order.get("flag") else ""
        print(f"  Result: {order['result_value']}"
              + (f" {order['result_unit']}" if order.get("result_unit") else "")
              + flag
              + (f" — {order['result_remarks']}" if order.get("result_remarks") else ""))
        print(f"  Result by {order.get('result_by') or '—'} on {order['result_at']}.")


def _print_prescription(rx):
    """Print one prescription with its medicines (CLI view) — the
    same facts the web print page shows: hospital, patient, doctor,
    date, medicine table and the dispensed state of each item."""
    print(f"  --- Prescription #{rx['id']} | {rx['date']} | {rx['status']} ---")
    print(f"  City Care Hospital")
    print(f"  Patient: {rx['patient_name']} (#{rx['patient_id']})")
    print(f"  Doctor: {rx['doctor_name']} ({rx['doctor_id']})"
          + (f" | Appointment {rx['apt_id']}" if rx.get("apt_id") else ""))
    for i, item in enumerate(rx["items"], 1):
        mark = " [dispensed]" if item["dispensed"] else ""
        print(f"    {i}. {item['medicine']} — {item['dose']} — "
              f"{item['timing']} — {item['duration']}"
              + (f" ({item['notes']})" if item.get("notes") else "")
              + mark)
    if rx["status"] == "Dispensed":
        print(f"  Dispensed by {rx['dispensed_by']} on {rx['dispensed_at']}.")
    print("  Doctor's signature: ____________________")


def discharge_patient_menu(hosp, role, user):
    """Discharge a patient (Step 13, menu 26) — with a confirmation
    step that shows exactly what will happen.

    The bed (when the patient occupies one) is freed at once and the
    discharge is recorded. Unpaid bills are shown as a WARNING only —
    they never block the discharge. A Doctor only discharges their
    own patients; a Receptionist cannot discharge at all.
    """
    try:
        pid = int(input("  Patient ID to discharge: "))
    except ValueError:
        return print("  Patient ID must be a number.")
    pat = hosp.patients_map.get(pid)
    if pat is None:
        return print("  Patient not found.")
    status = hosp.patient_discharge_status(pid)
    print(f"  Discharge {pat['name']} (#{pid})?")
    if status["bed_no"] is not None:
        print(f"    - bed {status['bed_no']} will be freed")
    else:
        print("    - no bed occupied (discharge from care)")
    if status["unpaid_bills"]:
        print(f"    - WARNING: {status['unpaid_bills']} unpaid bill(s),"
              f" Rs {status['unpaid_total']} still owed"
              " (discharge is NOT blocked, but collect it).")
    else:
        print("    - no unpaid bills")
    print("    - record, notes, appointments, bills and prescriptions"
          " are KEPT.")
    history = hosp.discharge_history(pid)
    if history:
        print(f"    - already discharged {len(history)} time(s) before"
              f" (latest {history[0]['discharged_at']}).")
    reason = input("  Reason (optional): ").strip()
    notes = input("  Notes (optional): ").strip()
    if input("  Type YES to confirm: ").strip().upper() != "YES":
        return print("  Cancelled — patient NOT discharged.")
    try:
        result = hosp.discharge_patient(
            pid, reason=reason, notes=notes,
            discharged_by=user["username"], role=role,
            user_doctor_id=user.get("doctor_id"))
    except (ValueError, PermissionError) as exc:
        return print(f"  {exc}")
    rec = result["discharge"]
    print(f"  Discharged: {pat['name']} (#{pid}) at {rec['discharged_at']}."
          + (f" Bed {result['bed_freed']} freed."
             if result["bed_freed"] is not None else " No bed to free."))


def prescriptions_menu(hosp, role, user):
    """Prescriptions (Step 13, menu 27): view a patient's
    prescriptions, write a new one, dispense one at the pharmacy,
    or print one.

    Writing is Admin + Doctor (a Doctor only for their own
    patients, under their own doctor); dispensing is Admin +
    Receptionist; viewing is every role — a Doctor linked to one
    doctor only ever sees that doctor's prescriptions.
    """
    while True:
        print("\n  --- Prescriptions ---")
        print("  1. View a patient's prescriptions")
        print("  2. Write a new prescription")
        print("  3. Dispense a prescription (pharmacy)")
        print("  4. Print a prescription")
        print("  5. Back")
        opt = input("  Choice: ").strip()
        if opt == "5":
            return
        if opt not in ("1", "2", "3", "4"):
            print("  Pick 1-5.")
            continue
        if opt == "1":
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            rows = hosp.list_prescriptions(
                patient_id=pid, role=role,
                user_doctor_id=user.get("doctor_id"))
            if not rows:
                print("  No prescriptions for this patient.")
                continue
            for rx in rows:
                _print_prescription(rx)
        elif opt == "2":
            if not can(role, "write_prescription"):
                print("  Only Admin and Doctors can write prescriptions.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            doctor_id = user.get("doctor_id")
            if role == "Doctor" and doctor_id:
                print(f"  Prescribing as {doctor_id} (your doctor).")
            else:
                doctor_id = input("  Doctor ID: ").strip().upper()
            apt_id = input("  Appointment ID (optional, e.g. APT-0001): "
                           "").strip() or None
            items = []
            print("  Medicines (empty name = done):")
            while True:
                medicine = input("    Medicine name: ").strip()
                if not medicine:
                    break
                dose = input("    Dose (e.g. 500mg): ").strip()
                timing = input("    Timing (e.g. 3 times a day after food): "
                               "").strip()
                duration = input("    Duration (e.g. 5 days): ").strip()
                notes = input("    Notes (optional): ").strip()
                items.append({"medicine": medicine, "dose": dose,
                              "timing": timing, "duration": duration,
                              "notes": notes})
            if not items:
                print("  No medicines — prescription NOT written.")
                continue
            try:
                rx = hosp.create_prescription(
                    pid, doctor_id, items, apt_id=apt_id,
                    prescribed_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Prescription #{rx['id']} written for "
                  f"{rx['patient_name']} by {rx['doctor_name']}.")
            _print_prescription(rx)
        elif opt == "3":
            if not can(role, "dispense_prescription"):
                print("  Only Admin and Receptionist dispense prescriptions.")
                continue
            try:
                rid = int(input("  Prescription ID: "))
            except ValueError:
                print("  Prescription ID must be a number.")
                continue
            rx = hosp.get_prescription(rid)
            if rx is None:
                print("  Prescription not found.")
                continue
            if rx["status"] == "Dispensed":
                print("  This prescription has already been dispensed.")
                continue
            _print_prescription(rx)
            pick = input("  Dispense which items? (all / numbers like 1,3): "
                         "").strip().lower()
            positions = None
            if pick not in ("", "all"):
                try:
                    positions = [int(x) - 1
                                 for x in pick.replace(",", " ").split()]
                except ValueError:
                    print("  Give item numbers like 1,3 — or 'all'.")
                    continue
            try:
                updated = hosp.dispense_prescription(
                    rid, dispensed_by=user["username"], role=role,
                    positions=positions)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Prescription #{rid} is now {updated['status']} "
                  f"({updated['dispensed_count']}/{updated['total_items']}"
                  " items dispensed).")
        elif opt == "4":
            try:
                rid = int(input("  Prescription ID: "))
            except ValueError:
                print("  Prescription ID must be a number.")
                continue
            rx = hosp.get_prescription(rid)
            if rx is None:
                print("  Prescription not found.")
                continue
            if role == "Doctor" and user.get("doctor_id") \
                    and user["doctor_id"].upper() != rx["doctor_id"]:
                print("  Doctors can only print their own prescriptions.")
                continue
            _print_prescription(rx)


def laboratory_menu(hosp, role, user):
    """Laboratory (Step 14, menu 28): the test catalogue, ordering
    tests for a patient, collecting samples, entering results,
    cancelling orders, and viewing lab history.

    The catalogue is Admin only. Ordering is Admin + Doctor (a
    Doctor only for their own patients, under their own doctor);
    collecting is Admin + Receptionist; entering a result is Admin
    + the ORDERING Doctor; cancelling is Admin + the ordering
    Doctor; viewing is every role — a Doctor linked to one doctor
    only ever sees that doctor's orders.
    """
    while True:
        print("\n  --- Laboratory ---")
        print("  1. Lab test catalogue (view / manage)")
        print("  2. Order lab tests for a patient")
        print("  3. Collect a sample")
        print("  4. Enter a result")
        print("  5. Cancel a lab order")
        print("  6. View a patient's lab history")
        print("  7. View all lab orders")
        print("  8. Back")
        opt = input("  Choice: ").strip()
        if opt == "8":
            return
        if opt not in ("1", "2", "3", "4", "5", "6", "7"):
            print("  Pick 1-8.")
            continue
        if opt == "1":
            tests = hosp.list_lab_tests()
            if not tests:
                print("  The lab catalogue is empty — Admin adds tests.")
            for t in tests:
                print(f"    #{t['id']} | {t['name']} ({t['category']})"
                      f" | Rs {t['price']}"
                      + (f" | Normal: {t['normal_range']}"
                         if t["normal_range"] else "")
                      + (f" | {t['notes']}" if t["notes"] else ""))
            if role != "Admin":
                continue
            sub = input("  Manage catalogue? (add / edit / delete / no): "
                        "").strip().lower()
            if sub == "add":
                name = input("  Test name: ").strip()
                print("  Category (Blood / Urine / Imaging / Other): ",
                      end="")
                category = input("").strip() or "Other"
                try:
                    price = int(input("  Price (Rs): ").strip() or "0")
                except ValueError:
                    print("  Price must be a whole number of rupees.")
                    continue
                normal_range = input(
                    "  Normal range (e.g. 70-110 mg/dL, blank if none): "
                    "").strip()
                notes = input("  Notes (optional): ").strip()
                try:
                    test = hosp.add_lab_test(
                        name, category, price, normal_range, notes,
                        role=role)
                except (ValueError, PermissionError) as exc:
                    print(f"  {exc}")
                    continue
                print(f"  Test #{test['id']} added: {test['name']} —"
                      f" Rs {test['price']}.")
            elif sub == "edit":
                try:
                    tid = int(input("  Test ID to edit: "))
                except ValueError:
                    print("  Test ID must be a number.")
                    continue
                test = hosp.get_lab_test(tid)
                if test is None:
                    print("  Lab test not found.")
                    continue
                print("  Blank keeps the current value.")
                name = input(f"  Name [{test['name']}]: ").strip() or None
                category = input(
                    f"  Category [{test['category']}]: ").strip() or None
                price_raw = input(
                    f"  Price (Rs) [{test['price']}]: ").strip()
                price = None
                if price_raw:
                    try:
                        price = int(price_raw)
                    except ValueError:
                        print("  Price must be a whole number of rupees.")
                        continue
                normal_range = input(
                    f"  Normal range [{test['normal_range']}]: "
                    "").strip()
                normal_range = normal_range if normal_range != "" else None
                notes = input(
                    f"  Notes [{test['notes']}]: ").strip()
                notes = notes if notes != "" else None
                try:
                    updated = hosp.edit_lab_test(
                        tid, name, category, price, normal_range, notes,
                        role=role)
                except (ValueError, PermissionError) as exc:
                    print(f"  {exc}")
                    continue
                print(f"  Test #{tid} updated: {updated['name']} —"
                      f" Rs {updated['price']}.")
            elif sub == "delete":
                try:
                    tid = int(input("  Test ID to delete: "))
                except ValueError:
                    print("  Test ID must be a number.")
                    continue
                try:
                    hosp.delete_lab_test(tid, role=role)
                except (ValueError, PermissionError) as exc:
                    print(f"  {exc}")
                    continue
                print(f"  Test #{tid} deleted.")
        elif opt == "2":
            if not can(role, "order_lab_test"):
                print("  Only Admin and Doctors can order lab tests.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            tests = hosp.list_lab_tests()
            if not tests:
                print("  The lab catalogue is empty — Admin adds tests.")
                continue
            for t in tests:
                print(f"    #{t['id']} | {t['name']} ({t['category']})"
                      f" | Rs {t['price']}")
            raw_ids = input(
                "  Test IDs to order (e.g. 1,3): ").strip()
            try:
                test_ids = [int(x) for x in
                            raw_ids.replace(",", " ").split()]
            except ValueError:
                print("  Give test IDs like 1,3.")
                continue
            if not test_ids:
                print("  No tests picked — nothing ordered.")
                continue
            doctor_id = user.get("doctor_id")
            if role == "Doctor" and doctor_id:
                print(f"  Ordering as {doctor_id} (your doctor).")
            else:
                doctor_id = input("  Doctor ID: ").strip().upper()
            apt_id = input("  Appointment ID (optional, e.g. APT-0001): "
                           "").strip() or None
            try:
                orders = hosp.order_lab_tests(
                    pid, test_ids, doctor_id, apt_id=apt_id,
                    ordered_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            total = sum(o["price"] for o in orders)
            print(f"  {len(orders)} test(s) ordered for "
                  f"{orders[0]['patient_name']} — Rs {total} total:")
            for o in orders:
                print(f"    Order #{o['id']}: {o['test_name']} —"
                      f" Rs {o['price']} (Ordered)")
        elif opt == "3":
            if not can(role, "collect_lab_sample"):
                print("  Only Admin and Receptionist collect samples.")
                continue
            try:
                oid = int(input("  Lab order ID: "))
            except ValueError:
                print("  Order ID must be a number.")
                continue
            try:
                order = hosp.collect_lab_order(
                    oid, collected_by=user["username"], role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Order #{oid}: sample collected —"
                  f" {order['test_name']} for {order['patient_name']}.")
        elif opt == "4":
            if not can(role, "enter_lab_result"):
                print("  Only Admin and the ordering Doctor enter results.")
                continue
            try:
                oid = int(input("  Lab order ID: "))
            except ValueError:
                print("  Order ID must be a number.")
                continue
            order = hosp.get_lab_order(oid)
            if order is None:
                print("  Lab order not found.")
                continue
            if order["status"] != "Sample Collected":
                print(f"  Only a collected sample can take a result —"
                      f" this one is {order['status']}.")
                continue
            _print_lab_order(order)
            value = input("  Result value: ").strip()
            unit = input("  Unit (optional, e.g. mg/dL): ").strip()
            remarks = input("  Remarks (optional): ").strip()
            try:
                updated = hosp.enter_lab_result(
                    oid, value, unit, remarks,
                    result_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            flag = f" [{updated['flag']}]" if updated.get("flag") else ""
            print(f"  Result saved — Order #{oid} is now Completed:"
                  f" {updated['result_value']}"
                  + (f" {updated['result_unit']}"
                     if updated.get("result_unit") else "")
                  + flag)
        elif opt == "5":
            if not can(role, "cancel_lab_order"):
                print("  Only Admin and the ordering Doctor cancel orders.")
                continue
            try:
                oid = int(input("  Lab order ID: "))
            except ValueError:
                print("  Order ID must be a number.")
                continue
            try:
                order = hosp.cancel_lab_order(
                    oid, cancelled_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Order #{oid} cancelled: {order['test_name']} for"
                  f" {order['patient_name']}.")
        elif opt == "6":
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            rows = hosp.list_lab_orders(
                patient_id=pid, role=role,
                user_doctor_id=user.get("doctor_id"))
            if not rows:
                print("  No lab orders for this patient.")
                continue
            for order in rows:
                _print_lab_order(order)
        elif opt == "7":
            status = input(
                "  Status filter (blank = all, e.g. Ordered / Completed): "
                "").strip() or None
            if status and status not in LAB_ORDER_STATUSES:
                print("  Status must be one of: "
                      + ", ".join(LAB_ORDER_STATUSES) + ".")
                continue
            rows = hosp.list_lab_orders(
                status=status, role=role,
                user_doctor_id=user.get("doctor_id"))
            if not rows:
                print("  No lab orders found.")
                continue
            for order in rows:
                print(f"    #{order['id']} | {order['date']} | "
                      f"{order['test_name']} | "
                      f"{order['patient_name']} (#{order['patient_id']}) | "
                      f"{order['doctor_name']} | Rs {order['price']} | "
                      f"{order['status']}"
                      + (f" | {order['result_value']}"
                         + (f" {order['result_unit']}"
                            if order.get("result_unit") else "")
                         + (f" [{order['flag']}]" if order.get("flag") else "")
                         if order["status"] == "Completed" else ""))


def _print_opd_visit(v):
    """One OPD visit on one CLI line (or two with the reason)."""
    when = v["date"] + (f" {v['time']}" if v.get("time") else "")
    print(f"    Visit #{v['id']} | {when} | {v['patient_name']}"
          f" (#{v['patient_id']}) | {v['doctor_name']} |"
          f" Rs {v['fee']} | {v['status']}"
          + (f" | Bill #{v['bill_id']}" if v.get("bill_id") else "")
          + (f" | APT {v['apt_id']}" if v.get("apt_id") else ""))
    print(f"      Reason: {v['reason']}")


def _print_ipd_admission(a):
    """One IPD admission on one CLI line (or two with the reason)."""
    print(f"    Admission #{a['id']} | {a['patient_name']}"
          f" (#{a['patient_id']}) | {a['doctor_name']} |"
          f" Bed {a['bed_no']} ({a['ward']}) | {a['status']}"
          f" | Admitted {a['admission_date']}"
          + (f" | Discharged {a['discharged_at']}"
             if a["status"] == "Discharged" else ""))
    if a.get("reason"):
        print(f"      Reason: {a['reason']}")


def opd_ipd_menu(hosp, role, user):
    """OPD / IPD (Step 15, menu 29): register OPD visits, start /
    complete / cancel them, bill a completed visit, admit patients
    to beds, and view admissions + bed occupancy.

    Registering is Admin + Receptionist (+ a Doctor for their own
    patients); starting and completing is Admin + the visit's own
    Doctor; cancelling is Admin + Receptionist + the visit's own
    Doctor; billing is Admin + Receptionist; admitting is Admin +
    Receptionist (bed management). Viewing is every role — a Doctor
    linked to one doctor only ever sees that doctor's visits and
    admissions. Discharge of an admitted patient goes through the
    Step 13 discharge flow (menu 26) — it closes the admission and
    frees the bed.
    """
    while True:
        print("\n  --- OPD / IPD ---")
        print("  1. Register an OPD visit (walk-in)")
        print("  2. Today's OPD visits (start / complete / cancel / bill)")
        print("  3. Admit a patient (IPD)")
        print("  4. Current admissions + bed occupancy")
        print("  5. View a patient's OPD / IPD history")
        print("  6. Back")
        opt = input("  Choice: ").strip()
        if opt == "6":
            return
        if opt not in ("1", "2", "3", "4", "5"):
            print("  Pick 1-6.")
            continue
        if opt == "1":
            if not can(role, "register_opd_visit"):
                print("  Only Admin, Doctors and Receptionist register"
                      " OPD visits.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            doctor_id = user.get("doctor_id")
            if role == "Doctor" and doctor_id:
                print(f"  Registering as {doctor_id} (your doctor).")
            else:
                doctor_id = input("  Doctor ID: ").strip().upper()
            reason = input("  Reason / complaint: ").strip()
            apt_id = input("  Appointment ID (optional, e.g. APT-0001): "
                           "").strip() or None
            time_raw = input("  Time (optional, HH:MM, blank = none): "
                             "").strip() or None
            try:
                visit = hosp.register_opd_visit(
                    pid, doctor_id, reason, apt_id=apt_id,
                    appt_time=time_raw, created_by=user["username"],
                    role=role, user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  OPD visit #{visit['id']} registered for "
                  f"{visit['patient_name']} with {visit['doctor_name']} —"
                  f" Rs {visit['fee']} (Waiting).")
        elif opt == "2":
            today = datetime.date.today().isoformat()
            rows = hosp.list_opd_visits(
                date=today, role=role,
                user_doctor_id=user.get("doctor_id"))
            if not rows:
                print("  No OPD visits today.")
                continue
            for v in rows:
                _print_opd_visit(v)
            try:
                vid = int(input(
                    "  Visit ID to change (blank = back): ").strip() or "0")
            except ValueError:
                print("  Visit ID must be a number.")
                continue
            if vid == 0:
                continue
            visit = hosp.get_opd_visit(vid)
            if visit is None:
                print("  OPD visit not found.")
                continue
            _print_opd_visit(visit)
            action = input(
                "  Action (start / complete / cancel / bill / back): "
                "").strip().lower()
            if action == "back" or not action:
                continue
            try:
                if action == "start":
                    updated = hosp.start_opd_visit(
                        vid, started_by=user["username"], role=role,
                        user_doctor_id=user.get("doctor_id"))
                    print(f"  Visit #{vid} is now In Consultation.")
                elif action == "complete":
                    updated = hosp.complete_opd_visit(
                        vid, completed_by=user["username"], role=role,
                        user_doctor_id=user.get("doctor_id"))
                    print(f"  Visit #{vid} is now Completed.")
                elif action == "cancel":
                    updated = hosp.cancel_opd_visit(
                        vid, cancelled_by=user["username"], role=role,
                        user_doctor_id=user.get("doctor_id"))
                    print(f"  Visit #{vid} cancelled.")
                elif action == "bill":
                    bill = hosp.generate_opd_bill(vid, role=role)
                    print(f"  Bill #{bill['id']} created —"
                          f" Total Rs {bill['total']} (Unpaid).")
                else:
                    print("  Pick start / complete / cancel / bill.")
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
        elif opt == "3":
            if not can(role, "admit_patient"):
                print("  Only Admin and Receptionist admit patients.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            doctor_id = input("  Doctor ID: ").strip().upper()
            # Step 18: ward first, then a free bed in that ward.
            wards = hosp.list_wards()
            for w in wards:
                print(f"  Ward #{w['id']} {w['name']} — free beds: "
                      + (", ".join(str(b["bed_no"])
                                   for b in w["beds"] if b["free"])
                         or "none"))
            try:
                wid = int(input("  Ward ID: "))
            except ValueError:
                print("  Ward ID must be a number.")
                continue
            ward = hosp.get_ward(wid)
            if ward is None:
                print("  Ward not found.")
                continue
            free = [b["bed_no"] for b in hosp.bed_occupancy()
                    if b["free"] and b["ward_id"] == wid]
            print("  Free beds in " + ward["name"] + ": "
                  + (", ".join(map(str, free)) if free else "none"))
            if not free:
                print("  No free beds in that ward — pick another"
                      " ward, or free a bed first.")
                continue
            try:
                bed_no = int(input("  Bed number: "))
            except ValueError:
                print("  Bed number must be a whole number.")
                continue
            reason = input("  Reason / diagnosis: ").strip()
            try:
                adm = hosp.admit_patient(
                    pid, doctor_id, bed_no, reason=reason,
                    admitted_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"),
                    ward_id=wid)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Admission #{adm['id']}: {adm['patient_name']} is"
                  f" now in Bed {bed_no} ({adm['ward']}) under"
                  f" {adm['doctor_name']}.")
        elif opt == "4":
            for w in hosp.list_wards():
                print(f"  {w['name']} — {w['occupied']} / "
                      f"{w['bed_count']} occupied:")
                for b in w["beds"]:
                    if b["free"]:
                        print(f"    Bed {b['bed_no']}: Free")
                    else:
                        print(f"    Bed {b['bed_no']}: {b['patient_name']}"
                              f" (#{b['patient_id']}) — {b['ward']}"
                              + (f" — Admission #{b['admission_id']}"
                                 if b["admission_id"] else ""))
            current = hosp.list_ipd_admissions(
                status="Admitted", role=role,
                user_doctor_id=user.get("doctor_id"))
            print(f"  Current admissions: {len(current)}")
            for a in current:
                _print_ipd_admission(a)
            history = hosp.list_ipd_admissions(
                status="Discharged", role=role,
                user_doctor_id=user.get("doctor_id"))
            if history:
                print(f"  Past admissions: {len(history)}")
                for a in history:
                    _print_ipd_admission(a)
        elif opt == "5":
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            if pid not in hosp.patients_map:
                print("  Patient not found.")
                continue
            visits = hosp.list_opd_visits(
                patient_id=pid, role=role,
                user_doctor_id=user.get("doctor_id"))
            if visits:
                print("  OPD visits:")
                for v in visits:
                    _print_opd_visit(v)
            else:
                print("  No OPD visits for this patient.")
            rows = hosp.list_ipd_admissions(
                patient_id=pid, role=role,
                user_doctor_id=user.get("doctor_id"))
            if rows:
                print("  IPD admissions:")
                for a in rows:
                    _print_ipd_admission(a)
            else:
                print("  No IPD admissions for this patient.")


def _print_staff(m):
    """One staff record as a single plain line."""
    print(f"  #{m['id']} {m['name']} — {m['role']} "
          f"({m['shift']}, {m['department'] or 'no department'}) — "
          f"{m['status']}"
          + (f" — Rs {m['salary']}/month" if m["salary"] else "")
          + (f" — {m['phone']}" if m["phone"] else "")
          + (f" — joined {m['joining_date']}" if m["joining_date"] else ""))


def staff_menu(hosp, role, user):
    """Staff Management (Step 16, menu 30): add staff, list /
    search / filter staff, edit staff, change status, delete staff
    (Admin only, with a YES confirmation), and the staff summary.

    Viewing is every role; adding, editing, changing status and
    deleting is Admin only. Deleting a staff member removes only
    that record — never patients, doctors, appointments or bills.
    """
    while True:
        print("\n  --- Staff Management ---")
        print("  1. Add a staff member (Admin only)")
        print("  2. List / search / filter staff")
        print("  3. Edit a staff member (Admin only)")
        print("  4. Change a staff member's status (Admin only)")
        print("  5. Delete a staff member (Admin only)")
        print("  6. Staff summary")
        print("  7. Back")
        opt = input("  Choice: ").strip()
        if opt == "7":
            return
        if opt not in ("1", "2", "3", "4", "5", "6"):
            print("  Pick 1-7.")
            continue
        if opt == "1":
            if not can(role, "manage_staff"):
                print("  Only Admin can add staff.")
                continue
            name = input("  Full name: ").strip()
            print("  Roles: " + ", ".join(STAFF_ROLES))
            staff_role = input("  Role: ").strip()
            phone = input("  Phone (optional): ").strip()
            print("  Shifts: " + ", ".join(STAFF_SHIFTS))
            shift = input("  Shift (blank = Morning): ").strip() or "Morning"
            print("  Departments: " + ", ".join(STAFF_DEPARTMENTS)
                  + " (or type another)")
            department = input("  Department / ward (optional): ").strip()
            joining = input("  Joining date YYYY-MM-DD "
                            "(blank = today): ").strip() or None
            salary_raw = input("  Monthly salary in Rs (blank = 0): "
                               "").strip()
            try:
                salary = int(salary_raw) if salary_raw else 0
            except ValueError:
                print("  Salary must be a whole number of rupees.")
                continue
            notes = input("  Notes (optional): ").strip()
            try:
                member = hosp.add_staff(
                    name, staff_role, phone=phone, shift=shift,
                    department=department, joining_date=joining,
                    salary=salary, notes=notes,
                    created_by=user["username"], user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Staff #{member['id']} added — {member['name']} "
                  f"({member['role']}, {member['shift']}, "
                  f"{member['department'] or 'no department'}).")
        elif opt == "2":
            q = input("  Search name / notes (blank = all): ").strip() or None
            print("  Roles: " + ", ".join(STAFF_ROLES))
            staff_role = input("  Role filter (blank = all): ").strip() or None
            print("  Shifts: " + ", ".join(STAFF_SHIFTS))
            shift = input("  Shift filter (blank = all): ").strip() or None
            print("  Statuses: " + ", ".join(STAFF_STATUSES))
            status = input("  Status filter (blank = all): ").strip() or None
            department = input("  Department filter (blank = all): "
                               "").strip() or None
            try:
                rows = hosp.list_staff(
                    role=staff_role, shift=shift, status=status,
                    department=department, q=q)
            except ValueError as exc:
                print(f"  {exc}")
                continue
            if not rows:
                print("  No staff found.")
                continue
            print(f"  {len(rows)} staff member(s):")
            for m in rows:
                _print_staff(m)
        elif opt == "3":
            if not can(role, "manage_staff"):
                print("  Only Admin can edit staff.")
                continue
            try:
                sid = int(input("  Staff ID: "))
            except ValueError:
                print("  Staff ID must be a number.")
                continue
            member = hosp.get_staff(sid)
            if member is None:
                print("  Staff member not found.")
                continue
            _print_staff(member)
            print("  Leave a field blank to keep it as it is.")
            name = input("  New name: ").strip()
            print("  Roles: " + ", ".join(STAFF_ROLES))
            staff_role = input("  New role: ").strip()
            phone = input("  New phone: ").strip()
            print("  Shifts: " + ", ".join(STAFF_SHIFTS))
            shift = input("  New shift: ").strip()
            department = input("  New department / ward: ").strip()
            joining = input("  New joining date YYYY-MM-DD: ").strip()
            salary_raw = input("  New monthly salary in Rs: ").strip()
            notes = input("  New notes: ").strip()
            fields = {}
            if name:
                fields["name"] = name
            if staff_role:
                fields["role"] = staff_role
            if phone:
                fields["phone"] = phone
            if shift:
                fields["shift"] = shift
            if department:
                fields["department"] = department
            if joining:
                fields["joining_date"] = joining
            if salary_raw:
                try:
                    fields["salary"] = int(salary_raw)
                except ValueError:
                    print("  Salary must be a whole number of rupees.")
                    continue
            if notes:
                fields["notes"] = notes
            if not fields:
                print("  Nothing to change.")
                continue
            try:
                updated = hosp.update_staff(sid, user_role=role, **fields)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Staff #{sid} updated.")
            _print_staff(updated)
        elif opt == "4":
            if not can(role, "manage_staff"):
                print("  Only Admin can change staff status.")
                continue
            try:
                sid = int(input("  Staff ID: "))
            except ValueError:
                print("  Staff ID must be a number.")
                continue
            member = hosp.get_staff(sid)
            if member is None:
                print("  Staff member not found.")
                continue
            _print_staff(member)
            print("  Statuses: " + ", ".join(STAFF_STATUSES))
            status = input("  New status: ").strip()
            try:
                updated = hosp.set_staff_status(sid, status,
                                                user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Staff #{sid} is now {updated['status']}.")
        elif opt == "5":
            if not can(role, "manage_staff"):
                print("  Only Admin can delete staff.")
                continue
            try:
                sid = int(input("  Staff ID: "))
            except ValueError:
                print("  Staff ID must be a number.")
                continue
            member = hosp.get_staff(sid)
            if member is None:
                print("  Staff member not found.")
                continue
            _print_staff(member)
            confirm = input("  Type YES to delete this staff member: "
                            "").strip()
            if confirm != "YES":
                print("  Not deleted.")
                continue
            try:
                removed = hosp.delete_staff(sid, user_role=role)
            except PermissionError as exc:
                print(f"  {exc}")
                continue
            print(f"  Staff #{sid} ({removed['name']}) deleted.")
        elif opt == "6":
            summary = hosp.staff_summary()
            print(f"  Total staff: {summary['total']}")
            print(f"  Active: {summary['active']} — On Leave: "
                  f"{summary['on_leave']} — Left: {summary['left']}")
            if summary["per_role"]:
                print("  Per role:")
                for role_name in sorted(summary["per_role"]):
                    print(f"    {role_name}: "
                          f"{summary['per_role'][role_name]}")


def _print_history_item(item):
    """One timeline line: date, kind label, title and details."""
    kind = item["kind"].replace("_", " ").title()
    when = item["date"] or "No date"
    if item["time"]:
        when += f" {item['time']}"
    doctor = f" — {item['doctor']}" if item["doctor"] else ""
    print(f"  [{when}] {kind}: {item['title']}{doctor}")
    if item["details"]:
        print(f"      {item['details']}")


def medical_records_menu(hosp, role, user):
    """Medical Records (Step 17, menu 31): one patient's complete
    history timeline, plus the doctor's clinical record entries.

    Viewing a history is every role (a Doctor only ever sees their
    OWN patients' history — the server and Hospital enforce it);
    adding and editing clinical entries is Admin + Doctor (a
    Doctor only for their own patients, under their own doctor);
    deleting an entry is Admin only, with a YES confirmation.
    """
    while True:
        print("\n  --- Medical Records ---")
        print("  1. Show a patient's full history")
        print("  2. Add a medical record entry (Admin / Doctor)")
        print("  3. Edit a medical record entry (Admin / Doctor)")
        print("  4. Delete a medical record entry (Admin only)")
        print("  5. Back")
        opt = input("  Choice: ").strip()
        if opt == "5":
            return
        if opt not in ("1", "2", "3", "4"):
            print("  Pick 1-5.")
            continue
        if opt == "1":
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            try:
                items = hosp.patient_history(
                    pid, role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            pat = hosp.patients_map.get(pid)
            summary = hosp.history_summary(
                pid, role=role, user_doctor_id=user.get("doctor_id"))
            print(f"  {pat['name']} (#{pid}) — {summary['total']}"
                  " record(s) in the history:")
            for item in items:
                _print_history_item(item)
        elif opt == "2":
            if not can(role, "manage_medical_records"):
                print("  Only Admin and Doctor can add medical records.")
                continue
            try:
                pid = int(input("  Patient ID: "))
            except ValueError:
                print("  Patient ID must be a number.")
                continue
            print("  Doctors:")
            for doc in hosp.doctors_map.values():
                print(f"    {doc['id']} — {doc['name']} ({doc['spec']})")
            doctor_id = input("  Doctor ID: ").strip().upper()
            print("  Types: " + ", ".join(RECORD_TYPES))
            record_type = input("  Type (blank = Consultation): "
                                "").strip() or "Consultation"
            title = input("  Title: ").strip()
            details = input("  Details: ").strip()
            date = input("  Date YYYY-MM-DD (blank = today): "
                         "").strip() or None
            apt_id = input("  Appointment ID (optional): "
                           "").strip() or None
            opd_raw = input("  OPD visit ID (optional): ").strip()
            try:
                opd_visit_id = int(opd_raw) if opd_raw else None
            except ValueError:
                print("  OPD visit ID must be a number.")
                continue
            try:
                record = hosp.add_medical_record(
                    pid, doctor_id, record_type, title, details,
                    apt_id=apt_id, opd_visit_id=opd_visit_id, date=date,
                    created_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Medical record #{record['id']} added — "
                  f"{record['record_type']}: {record['title']}.")
        elif opt == "3":
            if not can(role, "manage_medical_records"):
                print("  Only Admin and Doctor can edit medical records.")
                continue
            try:
                rid = int(input("  Medical record ID: "))
            except ValueError:
                print("  Medical record ID must be a number.")
                continue
            record = hosp.get_medical_record(rid)
            if record is None:
                print("  Medical record not found.")
                continue
            print(f"  #{record['id']} — {record['record_type']}: "
                  f"{record['title']} ({record['date']})")
            print(f"  {record['details']}")
            print("  Leave a field blank to keep it as it is.")
            print("  Types: " + ", ".join(RECORD_TYPES))
            record_type = input("  New type: ").strip()
            title = input("  New title: ").strip()
            details = input("  New details: ").strip()
            date = input("  New date YYYY-MM-DD: ").strip()
            apt_id = input("  New appointment ID: ").strip()
            fields = {}
            if record_type:
                fields["record_type"] = record_type
            if title:
                fields["title"] = title
            if details:
                fields["details"] = details
            if date:
                fields["date"] = date
            if apt_id:
                fields["apt_id"] = apt_id
            if not fields:
                print("  Nothing to change.")
                continue
            try:
                updated = hosp.update_medical_record(
                    rid, role=role,
                    user_doctor_id=user.get("doctor_id"), **fields)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Medical record #{rid} updated.")
            print(f"  {updated['record_type']}: {updated['title']}")
        elif opt == "4":
            if role != "Admin":
                print("  Only Admin can delete medical records.")
                continue
            try:
                rid = int(input("  Medical record ID: "))
            except ValueError:
                print("  Medical record ID must be a number.")
                continue
            record = hosp.get_medical_record(rid)
            if record is None:
                print("  Medical record not found.")
                continue
            print(f"  #{record['id']} — {record['record_type']}: "
                  f"{record['title']} ({record['date']})")
            print(f"  {record['details']}")
            confirm = input("  Type YES to delete this record: "
                            "").strip()
            if confirm != "YES":
                print("  Not deleted.")
                continue
            try:
                removed = hosp.delete_medical_record(rid, role=role)
            except PermissionError as exc:
                print(f"  {exc}")
                continue
            print(f"  Medical record #{rid} ({removed['title']})"
                  " deleted.")


def _print_ward(w, hosp):
    """One ward as a plain line with its occupancy, then its beds."""
    print(f"  #{w['id']} {w['name']} — {w['occupied']} / "
          f"{w['bed_count']} occupied ({w['occupancy_pct']}%)"
          + (f" — {w['notes']}" if w["notes"] else ""))
    for b in w["beds"]:
        if b["free"]:
            print(f"      Bed {b['bed_no']}: Free")
        else:
            print(f"      Bed {b['bed_no']}: {b['patient_name']}"
                  f" (#{b['patient_id']})"
                  + (f" — Admission #{b['admission_id']}"
                     if b["admission_id"] else ""))


def wards_menu(hosp, role, user):
    """Wards (Step 18, menu 32): list wards with occupancy, view a
    ward's beds, add / edit / delete a ward, add a bed to a ward,
    move a free bed to another ward, remove a free bed.

    Viewing is every role; adding, editing, deleting and all bed
    moves are Admin only. A ward can only be deleted when it has
    no beds at all; an occupied bed can never be moved or removed.
    Admissions still go through menu 29 (OPD / IPD) — now ward
    first, then a free bed in that ward.
    """
    while True:
        print("\n  --- Wards ---")
        print("  1. List wards with occupancy")
        print("  2. View one ward's beds")
        print("  3. Add a ward (Admin only)")
        print("  4. Edit a ward (Admin only)")
        print("  5. Delete a ward (Admin only)")
        print("  6. Add a bed to a ward (Admin only)")
        print("  7. Move a bed to another ward (Admin only)")
        print("  8. Remove a bed from a ward (Admin only)")
        print("  9. Back")
        opt = input("  Choice: ").strip()
        if opt == "9":
            return
        if opt not in ("1", "2", "3", "4", "5", "6", "7", "8"):
            print("  Pick 1-9.")
            continue
        if opt == "1":
            wards = hosp.list_wards()
            print(f"  {hosp.total_beds()} beds in {len(wards)} wards:")
            for w in wards:
                _print_ward(w, hosp)
        elif opt == "2":
            try:
                wid = int(input("  Ward ID: "))
            except ValueError:
                print("  Ward ID must be a number.")
                continue
            wards = [w for w in hosp.list_wards() if w["id"] == wid]
            if not wards:
                print("  Ward not found.")
                continue
            _print_ward(wards[0], hosp)
        elif opt == "3":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            name = input("  Ward name: ").strip()
            notes = input("  Notes (optional): ").strip()
            try:
                ward = hosp.add_ward(
                    name, notes=notes, created_by=user["username"],
                    user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Ward #{ward['id']} '{ward['name']}' added —"
                  " it has no beds yet, add some with option 6.")
        elif opt == "4":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            try:
                wid = int(input("  Ward ID: "))
            except ValueError:
                print("  Ward ID must be a number.")
                continue
            ward = hosp.get_ward(wid)
            if ward is None:
                print("  Ward not found.")
                continue
            print(f"  #{ward['id']} {ward['name']}"
                  + (f" — {ward['notes']}" if ward["notes"] else ""))
            name = input("  New name (blank keeps it): ").strip()
            notes = input("  New notes (blank keeps them): ").strip()
            fields = {}
            if name:
                fields["name"] = name
            if notes:
                fields["notes"] = notes
            if not fields:
                print("  Nothing to change.")
                continue
            try:
                updated = hosp.update_ward(wid, user_role=role,
                                           **fields)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Ward #{wid} is now '{updated['name']}'.")
        elif opt == "5":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            try:
                wid = int(input("  Ward ID: "))
            except ValueError:
                print("  Ward ID must be a number.")
                continue
            ward = hosp.get_ward(wid)
            if ward is None:
                print("  Ward not found.")
                continue
            print(f"  #{ward['id']} {ward['name']} — "
                  f"{ward['bed_count']} bed(s)")
            confirm = input("  Type YES to delete this ward: "
                            "").strip()
            if confirm != "YES":
                print("  Not deleted.")
                continue
            try:
                removed = hosp.delete_ward(wid, user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Ward '{removed['name']}' deleted.")
        elif opt == "6":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            try:
                wid = int(input("  Ward ID: "))
            except ValueError:
                print("  Ward ID must be a number.")
                continue
            try:
                bed_no = hosp.add_bed_to_ward(wid, user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Bed {bed_no} added to ward #{wid}.")
        elif opt == "7":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            try:
                bed_no = int(input("  Bed number to move: "))
                wid = int(input("  Move to ward ID: "))
            except ValueError:
                print("  Bed number and ward ID must be numbers.")
                continue
            try:
                new_ward = hosp.move_bed(bed_no, wid, user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            print(f"  Bed {bed_no} is now in {new_ward['name']}.")
        elif opt == "8":
            if role != "Admin":
                print("  Only Admin can manage wards.")
                continue
            try:
                bed_no = int(input("  Bed number to remove: "))
            except ValueError:
                print("  Bed number must be a number.")
                continue
            try:
                removed = hosp.remove_bed(bed_no, user_role=role)
            except (ValueError, PermissionError) as exc:
                print(f"  {exc}")
                continue
            if removed is None:
                print(f"  Bed {bed_no} does not exist.")
                continue
            print(f"  Bed {bed_no} removed.")


def _print_display_queue(hosp):
    """The live waiting-room queue, per doctor — now serving +
    next tokens (first names only, like the TV screen). Returns
    the queue so the menu can offer actions on it."""
    queue = hosp.display_queue()
    total = sum(q["waiting_count"] for q in queue)
    print(f"  Today — {total} patient(s) waiting:")
    if not queue:
        print("  No doctors yet — ask Admin to add one first.")
        return queue
    for q in queue:
        now = q["now_serving"]
        now_txt = (f"NOW SERVING: {now['token']} "
                   f"({_first_name(now['patient_name'])})"
                   if now else "nobody being served")
        nxt = ", ".join(
            f"{a['token']} ({_first_name(a['patient_name'])})"
            for a in q["next"])
        more = (f" +{q['waiting_count'] - len(q['next'])} more"
                if q["waiting_count"] > len(q["next"]) else "")
        print(f"  {q['doctor_name']} ({q['department']}) — {now_txt}"
              + (f" | Next: {nxt}{more}"
                 if nxt else " | No patients waiting"))
    return queue


def opd_display_menu(hosp, role, user):
    """OPD Display (Step 19, menu 33): the live waiting-room queue
    per doctor — now serving + next tokens — with Call Next,
    Call Again and Complete. Admin and Receptionist may call any
    doctor's queue; a Doctor only their own (a Doctor with no
    linked doctor sees every queue, like elsewhere).
    """
    while True:
        print("\n  --- OPD Display (live queue) ---")
        _print_display_queue(hosp)
        print("  1. Call Next")
        print("  2. Call Again")
        print("  3. Complete the token being served")
        print("  4. Refresh")
        print("  5. Back")
        opt = input("  Choice: ").strip()
        if opt == "5":
            return
        if opt == "4":
            continue
        if opt not in ("1", "2", "3"):
            print("  Pick 1-5.")
            continue
        doc_id = input("  Doctor ID: ").strip().upper()
        if not doc_id:
            print("  Doctor ID is required.")
            continue
        if role == "Doctor" and user.get("doctor_id") \
                and user["doctor_id"].upper() != doc_id:
            print("  Doctors can only call tokens in their own queue.")
            continue
        try:
            if opt == "1":
                called = hosp.call_next(
                    doc_id, changed_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
                print(f"  Now serving {called['token']} "
                      f"({called['patient_name']}) with "
                      f"{called['doctor_name']}.")
            elif opt == "2":
                serving = hosp.call_again(
                    doc_id, role=role,
                    user_doctor_id=user.get("doctor_id"))
                print(f"  Calling again: {serving['token']} "
                      f"({serving['patient_name']}) — "
                      f"{serving['doctor_name']} ke paas jayen.")
            else:
                serving = hosp.call_again(
                    doc_id, role=role,
                    user_doctor_id=user.get("doctor_id"))
                updated = hosp.update_status(
                    doc_id, serving["token"], "Completed",
                    changed_by=user["username"], role=role,
                    user_doctor_id=user.get("doctor_id"))
                print(f"  {updated['token']} completed — "
                      f"{updated['doctor_name']} is free for the "
                      "next token.")
        except (ValueError, PermissionError) as exc:
            print(f"  {exc}")
            continue


def qr_card_menu(hosp, role, user):
    """QR Patient Card (Step 20, menu 34): show a patient's card
    details + QR payload, and write a printable card HTML file
    (patient-card-<id>.html) into the current directory — open it
    in a browser and print it. The file is standalone (inline CSS
    + the QR as inline SVG, no external files). The QR payload is
    just the patient link — no medical data — so every role may
    open a card (a Doctor only their own patients, like Medical
    Records).
    """
    try:
        pid = int(input("  Patient ID: "))
    except ValueError:
        return print("  Patient ID must be a number.")
    try:
        result = hosp.patient_qr_card(
            pid, role=role, user_doctor_id=user.get("doctor_id"))
    except (ValueError, PermissionError) as exc:
        return print(f"  {exc}")
    card = result["card"]
    print(f"  --- Patient Card #{card['id']} ---")
    print(f"  Name: {card['name']}")
    print(f"  Age: {card['age']} | Gender: {card['gender'] or '—'}")
    print(f"  Blood Group: {card['blood_group'] or '—'}")
    print(f"  Emergency Contact: {card['emergency_contact_name'] or '—'}"
          + (f" ({card['emergency_contact_phone']})"
             if card['emergency_contact_phone'] else ""))
    print(f"  QR payload: {result['payload']}")
    print("  (Scan the code to open this patient's record.)")
    save = input("  Write the printable card file? (y/n): ").strip().lower()
    if save not in ("y", "yes"):
        return
    try:
        filename, html_text = hosp.patient_qr_card_html(
            pid, role=role, user_doctor_id=user.get("doctor_id"))
        with open(filename, "w", encoding="utf-8") as handle:
            handle.write(html_text)
    except (ValueError, PermissionError) as exc:
        return print(f"  {exc}")
    except OSError as exc:
        return print(f"  Could not write the file: {exc}")
    print(f"  Card written to {filename} — open it in a browser"
          " and print it.")


def change_password_prompt(auth, user):
    """Let the logged-in user change their own password."""
    current = getpass.getpass("  Current password: ")
    new = getpass.getpass("  New password: ")
    again = getpass.getpass("  New password again: ")
    if new != again:
        return print("  New passwords do not match.")
    try:
        ok = auth.change_password(user["username"], current, new)
    except ValueError as exc:
        return print(f"  {exc}")
    print("  Password changed." if ok else "  Wrong current password.")


# Menu choices and the permission each one needs. "view" actions are
# open to every role; anything not listed here is Admin-only.
MENU = [
    ("1", "Add Patient", "add_patient"),
    ("2", "View Sorted", "view"),
    ("3", "Find Patient", "view"),
    ("4", "Add Note", "add_note"),
    ("5", "Doctors", "view"),
    ("6", "Book Appt", "book_appointment"),
    ("7", "Beds", "manage_beds"),
    ("8", "Undo", "undo"),
    ("9", "Pharmacy Q", "pharmacy"),
    ("10", "Shifts", "view"),
    ("11", "Dashboard & Exit", "view"),
    ("12", "My Appointments", "view"),   # Doctor only (own queue)
    ("13", "Users (Admin)", "manage_users"),
    ("14", "Change My Password", "view"),
    ("15", "Billing", "view_bills"),
    ("16", "Reports", "view_reports"),
    ("17", "Schedule", "view"),   # Step 4: appointments by date
    ("18", "Edit Patient", "edit_patient"),    # Step 5
    ("19", "Delete Patient", "delete_patient"),  # Step 5, Admin only
    ("20", "Appointment Status", "update_appointment_status"),  # Step 6
    ("21", "All Appointments", "view"),  # Step 9: table + details
    ("22", "Calendar", "view"),  # Step 10: day/week/month calendar
    ("23", "Availability", "view_availability"),  # Step 11: doctor availability
    ("24", "Leave & Holidays", "view_availability"),  # Step 11: leave + holidays
    ("25", "Notifications", "view"),  # Step 12: in-app notifications
    ("26", "Discharge Patient", "discharge_patient"),  # Step 13: discharge
    ("27", "Prescriptions", "view_prescriptions"),  # Step 13: prescriptions
    ("28", "Laboratory", "view_lab"),  # Step 14: lab tests + orders
    ("29", "OPD / IPD", "view_opd_ipd"),  # Step 15: OPD visits + admissions
    ("30", "Staff Management", "view_staff"),  # Step 16: non-doctor staff
    ("31", "Medical Records", "view_medical_records"),  # Step 17: patient history + clinical entries
    ("32", "Wards", "view_wards"),  # Step 18: wards with their beds
    ("33", "OPD Display", "view_opd_display"),  # Step 19: live queue + call next/again/complete
    ("34", "QR Patient Card", "view"),  # Step 20: printable card + QR code
]


def main():
    hosp = Hospital(db_path=DEFAULT_DB_PATH)
    auth = AuthStore(DEFAULT_DB_PATH)
    user = login_prompt(auth)
    if user is None:
        print("  Bye.")
        return
    role = user["role"]
    print(f"  Role: {role} — you can only use the options shown below.")

    while True:
        print("\n--- Menu ---")
        for num, label, action in MENU:
            if num == "12" and role != "Doctor":
                continue  # My Appointments is only for Doctors
            if not can(role, action):
                continue
            print(f"  {num}. {label}")
        choice = input("Choice: ").strip()
        allowed = {num: action for num, _, action in MENU}
        if choice == "12" and role != "Doctor":
            print("  Only Doctors have 'My Appointments'.")
            continue
        if choice not in allowed or not can(role, allowed[choice]):
            print(f"  Not allowed for your role ({role}).")
            continue
        if choice == "1":
            add_patient_menu(hosp)
        elif choice == "2":
            hosp.show_sorted("age" if input("Sort by (id/age): ").strip() == "age" else "id")
        elif choice == "3":
            find_patient_menu(hosp)
        elif choice == "4":
            hosp.add_note(int(input("ID: ")), input("Note: "))
        elif choice == "5":
            hosp.doctors_menu(role)
        elif choice == "6":
            # Step 8: the full booking form — search or register a
            # patient inline, pick department/doctor, date/time/type.
            book_appointment_menu(hosp)
        elif choice == "7":
            hosp.beds_menu()
        elif choice == "8":
            hosp.undo()
        elif choice == "9":
            hosp.pharmacy_menu()
        elif choice == "10":
            hosp.shift_menu()
        elif choice == "11":
            hosp.dashboard()
            break
        elif choice == "12":
            if user["doctor_id"]:
                hosp.show_doctor_queue(user["doctor_id"])
            else:
                print("  No doctor linked to your account — ask Admin to link one.")
                print("  Showing all queues for now:")
                for doc_id in hosp.doctors_map:
                    hosp.show_doctor_queue(doc_id)
        elif choice == "13":
            users_menu(auth)
        elif choice == "14":
            change_password_prompt(auth, user)
        elif choice == "15":
            billing_menu(hosp, role)
        elif choice == "16":
            reports_menu(hosp, role, user)
        elif choice == "17":
            schedule_menu(hosp)
        elif choice == "18":
            edit_patient_menu(hosp)
        elif choice == "19":
            delete_patient_menu(hosp)
        elif choice == "20":
            appointment_status_menu(hosp, role, user)
        elif choice == "21":
            appointments_table_menu(hosp, role, user)
        elif choice == "22":
            calendar_menu(hosp, role, user)
        elif choice == "23":
            availability_menu(hosp, role, user)
        elif choice == "24":
            leave_holidays_menu(hosp, role, user)
        elif choice == "25":
            notifications_menu(hosp, role, user)
        elif choice == "26":
            discharge_patient_menu(hosp, role, user)
        elif choice == "27":
            prescriptions_menu(hosp, role, user)
        elif choice == "28":
            laboratory_menu(hosp, role, user)
        elif choice == "29":
            opd_ipd_menu(hosp, role, user)
        elif choice == "30":
            staff_menu(hosp, role, user)
        elif choice == "31":
            medical_records_menu(hosp, role, user)
        elif choice == "32":
            wards_menu(hosp, role, user)
        elif choice == "33":
            opd_display_menu(hosp, role, user)
        elif choice == "34":
            qr_card_menu(hosp, role, user)


if __name__ == "__main__":
    main()