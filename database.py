"""SQLite persistence for the Hospital Management System.

Step 1 of the improvement plan: data used to live only in memory, so every
restart wiped patients, appointments, beds and the pharmacy queue. This
module saves the whole Hospital state into one SQLite file (default
``hospital.db`` next to ``hospital.py``) and loads it back on startup.

Only the Python standard library is used (``sqlite3``) — no new
dependencies. The undo stack is deliberately NOT saved: undo is a
session thing, it starts empty after a restart (this is noted in the
docs). Everything else survives: patients + notes, doctors, appointment
queues (with their token numbering), beds, pharmacy queue, shift rotation.

Design notes
------------
* One short-lived connection per save/load — safe under the server's
  threading lock and avoids stale-connection problems.
* Save rewrites all tables inside a single transaction, so the file is
  never left half-written.
* A ``meta`` row ``initialized=1`` marks a database that already holds
  real state. A fresh/empty file is saved with the Hospital's fresh
  state (empty everything) on first load.
* Appointment heap rows are stored in heap order (``heap_pos``) and put
  back in the same order, so the binary heap keeps working unchanged.
  Each doctor's token counter (``queue_count``) is stored too, so token
  numbers keep counting up after a restart (no duplicate E-1/N-1).
* Shift rotation is stored in duty order (front of the circular queue
  first) and rebuilt by enqueueing in that order.
* Step 3 (Billing + Reports): patients carry a ``registered`` date and
  appointments a booking ``date`` (see hospital.py), so the daily
  report can count "today". Older database files that lack these
  columns are migrated on connect (``ALTER TABLE ... ADD COLUMN``) —
  old rows just get NULL, i.e. "date unknown", and are never counted
  for any day.
* Step 4 (Appointment Date & Time): appointments also carry the
  SCHEDULED date/time (``appt_date`` / ``appt_time``) — when the
  patient should come, which is different from the booking ``date``
  (when the token was issued). Same migration pattern: older files get
  the columns added, old rows keep NULL ("no date/time set") and keep
  working — they just never appear in a dated schedule view.
* Step 6 (Appointment Statuses): appointments carry a ``status``
  (Pending, Confirmed, Checked In, In Progress, Completed, Cancelled,
  No Show) — new bookings start Pending. Older files get the column
  added and old rows load as Pending. Status history lives in its own
  table (``appointment_status_history``) managed by status_history.py
  — this module never touches it.
* Step 8 (Book Appointment form): patients carry ``father_name`` /
  ``phone`` / ``gender``, and appointments carry ``apt_id`` /
  ``appt_type`` / ``reason`` / ``notes``. Older files get the columns
  added; old rows load with the new fields empty (APT ID None, type
  General). The Appointment ID counter lives in ``meta`` as
  ``apt_counter`` — the next number to hand out — so an ID is never
  reused after a restart.
* Step 20 (QR Patient Card): patients carry ``blood_group`` /
  ``emergency_contact_name`` / ``emergency_contact_phone``. Older
  files get the columns added; old rows load with the new fields
  empty (shown as "—" on the card).
"""

import os
import sqlite3

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patients(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    age INTEGER NOT NULL,
    problem TEXT NOT NULL,
    visits INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL,
    registered TEXT,
    father_name TEXT,
    phone TEXT,
    gender TEXT,
    blood_group TEXT,
    emergency_contact_name TEXT,
    emergency_contact_phone TEXT
);
CREATE TABLE IF NOT EXISTS patient_notes(
    patient_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    note TEXT NOT NULL,
    PRIMARY KEY (patient_id, position)
);
CREATE TABLE IF NOT EXISTS doctors(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    spec TEXT NOT NULL,
    fee INTEGER NOT NULL,
    queue_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS appointments(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id TEXT NOT NULL,
    heap_pos INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    token TEXT NOT NULL,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    fee INTEGER NOT NULL,
    date TEXT,
    appt_date TEXT,
    appt_time TEXT,
    status TEXT,
    apt_id TEXT,
    appt_type TEXT,
    reason TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS beds(
    bed_no INTEGER PRIMARY KEY,
    patient_id INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pharmacy(
    position INTEGER PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shifts(
    position INTEGER PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _notes_of(patient):
    """Walk a patient's notes LinkedList and return the texts in order."""
    out = []
    node = patient["notes"].head
    while node is not None:
        out.append(node.val)
        node = node.next
    return out


def _queue_items(queue):
    """Walk a linked-list Queue and return its values in order."""
    out = []
    node = queue.front
    while node is not None:
        out.append(node.val)
        node = node.next
    return out


def _shifts_in_order(hospital):
    """Shift rotation in duty order (front of the circular queue first)."""
    q = hospital.shift_q
    return [q.items[(q.front + i) % q.size] for i in range(q.total)]


class Database:
    """Saves and loads a Hospital object's state to a SQLite file."""

    def __init__(self, path):
        self.path = os.path.abspath(path)

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        self._migrate(conn)
        return conn

    @staticmethod
    def _migrate(conn):
        """Add Step 3 / Step 4 / Step 6 / Step 8 / Step 20 columns to
        databases created earlier.

        ``CREATE TABLE IF NOT EXISTS`` never touches an existing table,
        so an older hospital.db would otherwise miss ``registered`` /
        ``date`` / ``appt_date`` / ``appt_time`` / ``status`` /
        ``father_name`` / ``phone`` / ``gender`` / ``apt_id`` /
        ``appt_type`` / ``reason`` / ``notes`` / ``blood_group`` /
        ``emergency_contact_name`` / ``emergency_contact_phone`` and
        the INSERTs below would fail. Old rows keep NULL (date
        unknown / no date/time set / status Pending / no father name,
        phone, gender or appointment details / no blood group or
        emergency contact) — the daily report simply never counts
        them, the schedule view skips appointments with no scheduled
        date, and old appointments load as Pending with no APT ID.
        """
        for table, column in (("patients", "registered"),
                             ("patients", "father_name"),
                             ("patients", "phone"),
                             ("patients", "gender"),
                             ("patients", "blood_group"),
                             ("patients", "emergency_contact_name"),
                             ("patients", "emergency_contact_phone"),
                             ("appointments", "date"),
                             ("appointments", "appt_date"),
                             ("appointments", "appt_time"),
                             ("appointments", "status"),
                             ("appointments", "apt_id"),
                             ("appointments", "appt_type"),
                             ("appointments", "reason"),
                             ("appointments", "notes")):
            cols = [row[1] for row in conn.execute(
                f"PRAGMA table_info({table})")]
            if column not in cols:
                conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
        conn.commit()

    # ------------------------------------------------------------ save
    def save(self, hospital):
        """Write the whole Hospital state to the database (one transaction)."""
        with self._connect() as conn:
            conn.execute("DELETE FROM patient_notes")
            conn.execute("DELETE FROM patients")
            conn.execute("DELETE FROM appointments")
            conn.execute("DELETE FROM doctors")
            conn.execute("DELETE FROM beds")
            conn.execute("DELETE FROM pharmacy")
            conn.execute("DELETE FROM shifts")

            for pos, pat in enumerate(hospital.patients_list):
                conn.execute(
                    "INSERT INTO patients(id, name, age, problem, visits,"
                    " position, registered, father_name, phone, gender,"
                    " blood_group, emergency_contact_name,"
                    " emergency_contact_phone)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (pat["id"], pat["name"], pat["age"], pat["problem"],
                     pat["visits"], pos, pat.get("registered"),
                     pat.get("father_name") or None,
                     pat.get("phone") or None,
                     pat.get("gender") or None,
                     pat.get("blood_group") or None,
                     pat.get("emergency_contact_name") or None,
                     pat.get("emergency_contact_phone") or None),
                )
                for npos, note in enumerate(_notes_of(pat)):
                    conn.execute(
                        "INSERT INTO patient_notes(patient_id, position, note)"
                        " VALUES (?, ?, ?)",
                        (pat["id"], npos, note),
                    )

            for doc in hospital.doctors_map.values():
                conn.execute(
                    "INSERT INTO doctors(id, name, spec, fee, queue_count)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (doc["id"], doc["name"], doc["spec"], doc["fee"],
                     doc["queue"].count),
                )
                for hpos, row in enumerate(doc["queue"].heap):
                    # heap row: (priority, count, token, pid, name, fee,
                    #            booked date, appt_date, appt_time,
                    #            status, apt_id, appt_type, reason,
                    #            notes). Rows built before Step 3 have
                    # no 7th field, rows built before Step 4 have no
                    # 8th/9th field, rows built before Step 6 have no
                    # 10th field (they save as Pending), rows built
                    # before Step 8 have no 11th–14th field (they save
                    # as NULL/empty — no APT ID, type General).
                    conn.execute(
                        "INSERT INTO appointments(doctor_id, heap_pos, priority,"
                        " seq, token, patient_id, patient_name, fee, date,"
                        " appt_date, appt_time, status, apt_id, appt_type,"
                        " reason, notes)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (doc["id"], hpos, row[0], row[1], row[2], row[3],
                         row[4], row[5], row[6] if len(row) > 6 else None,
                         row[7] if len(row) > 7 else None,
                         row[8] if len(row) > 8 else None,
                         row[9] if len(row) > 9 else "Pending",
                         row[10] if len(row) > 10 else None,
                         row[11] if len(row) > 11 else None,
                         row[12] if len(row) > 12 else None,
                         row[13] if len(row) > 13 else None),
                    )

            for i, pid in enumerate(hospital.beds):
                conn.execute(
                    "INSERT INTO beds(bed_no, patient_id) VALUES (?, ?)",
                    (i + 1, pid),
                )

            for pos, value in enumerate(_queue_items(hospital.pharmacy_q)):
                conn.execute(
                    "INSERT INTO pharmacy(position, value) VALUES (?, ?)",
                    (pos, value),
                )

            for pos, value in enumerate(_shifts_in_order(hospital)):
                conn.execute(
                    "INSERT INTO shifts(position, value) VALUES (?, ?)",
                    (pos, value),
                )

            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('initialized', '1')"
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value)"
                " VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            # Step 8: the Appointment ID counter — the next number to
            # hand out (APT-0001, ...). Saved on every save, so an ID
            # is never reused after a restart.
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value)"
                " VALUES ('apt_counter', ?)",
                (str(hospital.apt_counter),),
            )
            conn.commit()

    # ------------------------------------------------------------ load
    def load(self, hospital):
        """Rebuild a Hospital object's state from the database.

        If the file is fresh (no ``initialized`` marker), the Hospital
        keeps the empty state it was just built with and that state is
        saved, so the next start loads it back.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'initialized'"
            ).fetchone()
            if not row:
                self.save(hospital)
                return False

            from hospital import CircularQueue, LinkedList, PriorityQueue

            # ---- patients (+ notes), in original insertion order
            hospital.patients_map, hospital.patients_list = {}, []
            for pid, name, age, problem, visits, registered, father_name, phone, gender, blood_group, emergency_contact_name, emergency_contact_phone in conn.execute(
                "SELECT id, name, age, problem, visits, registered,"
                " father_name, phone, gender, blood_group,"
                " emergency_contact_name, emergency_contact_phone"
                " FROM patients"
                " ORDER BY position"
            ):
                notes = LinkedList()
                for (note,) in conn.execute(
                    "SELECT note FROM patient_notes WHERE patient_id = ?"
                    " ORDER BY position",
                    (pid,),
                ):
                    notes.add_last(note)
                pat = {"id": pid, "name": name, "age": age,
                       "problem": problem, "visits": visits, "notes": notes,
                       "registered": registered,
                       "father_name": father_name or "",
                       "phone": phone or "", "gender": gender or "",
                       "blood_group": blood_group or "",
                       "emergency_contact_name":
                           emergency_contact_name or "",
                       "emergency_contact_phone":
                           emergency_contact_phone or ""}
                hospital.patients_map[pid] = pat
                hospital.patients_list.append(pat)

            # Step 8: the Appointment ID counter — the next number to
            # hand out. A database from before Step 8 has no such row
            # and starts at 1 (its old appointments never had IDs).
            counter_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'apt_counter'"
            ).fetchone()
            try:
                hospital.apt_counter = int(counter_row[0]) \
                    if counter_row else 1
            except (TypeError, ValueError):
                hospital.apt_counter = 1
            if hospital.apt_counter < 1:
                hospital.apt_counter = 1

            # ---- doctors + their appointment heaps
            hospital.doctors_map = {}
            for doc_id, name, spec, fee, count in conn.execute(
                "SELECT id, name, spec, fee, queue_count FROM doctors"
            ):
                queue = PriorityQueue()
                queue.count = count
                queue.heap = [
                    (priority, seq, token, pat_id, pat_name, fee_, date_,
                     appt_date, appt_time,
                     status_ if status_ else "Pending",
                     apt_id, appt_type, reason, notes)
                    for priority, seq, token, pat_id, pat_name, fee_, date_, appt_date, appt_time, status_, apt_id, appt_type, reason, notes in conn.execute(
                        "SELECT priority, seq, token, patient_id, patient_name, fee, date,"
                        " appt_date, appt_time, status, apt_id, appt_type, reason, notes"
                        " FROM appointments WHERE doctor_id = ? ORDER BY heap_pos",
                        (doc_id,),
                    )
                ]
                hospital.doctors_map[doc_id] = {
                    "id": doc_id, "name": name, "spec": spec, "fee": fee,
                    "queue": queue,
                }

            # ---- beds (0 = free). Step 18: beds are no longer
            # always 1-10 — a ward can gain beds — so the list
            # grows to fit the highest saved bed number instead of
            # dropping beds past NUM_BEDS.
            hospital.beds = [0] * hospital.NUM_BEDS
            for bed_no, pid in conn.execute(
                "SELECT bed_no, patient_id FROM beds"
            ):
                if bed_no >= 1:
                    while len(hospital.beds) < bed_no:
                        hospital.beds.append(0)
                    hospital.beds[bed_no - 1] = pid

            # ---- pharmacy queue (FIFO order)
            for (value,) in conn.execute(
                "SELECT value FROM pharmacy ORDER BY position"
            ):
                hospital.pharmacy_q.enqueue(value)

            # ---- shift rotation (duty order). The fresh Hospital's
            # shift queue starts empty, so reset it first and then
            # rebuild it from the saved rows.
            hospital.shift_q = CircularQueue(20)
            for (value,) in conn.execute(
                "SELECT value FROM shifts ORDER BY position"
            ):
                hospital.shift_q.enqueue(value)

            # Step 8: never hand out an Appointment ID twice — if the
            # saved counter somehow fell behind the appointments that
            # are already stored, push it above the highest APT number
            # in use.
            highest = 0
            for doc in hospital.doctors_map.values():
                for row in doc["queue"].heap:
                    apt_id = row[10] if len(row) > 10 else None
                    if apt_id and apt_id.startswith("APT-"):
                        try:
                            highest = max(highest, int(apt_id[4:]))
                        except ValueError:
                            pass
            if hospital.apt_counter <= highest:
                hospital.apt_counter = highest + 1

            return True
