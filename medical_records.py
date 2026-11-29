"""Medical records for the Hospital Management System.

Step 17 of the improvement plan — the LAST dashboard "Soon"
module (after this step no sidebar item carries a "Soon" badge):
one patient's complete history in one place, plus the doctor's
own clinical record entries (diagnosis, symptoms, treatment plan)
added per patient.

A **clinical record entry** is written by a doctor (or Admin) for
one patient: a date (YYYY-MM-DD, blank means today), a type
(Consultation / Diagnosis / Lab Review / Prescription Note /
Follow-up / Procedure / Other), a title and the details, optionally
linked to one appointment (APT ID) or one OPD visit. These are
CLINICAL content: only Admin and Doctor add or edit them — a
Receptionist never writes clinical records (the fine role rules
live in ``Hospital.add_medical_record`` /
``Hospital.update_medical_record``); deleting an entry is Admin
only.

The **patient history timeline** is NOT stored here — it is built
by ``Hospital.patient_history`` by AGGREGATING the data that
already exists (appointments, OPD visits, IPD admissions, lab
orders, prescriptions, discharges, bills, notes) together with
these entries, newest first. Nothing is duplicated, so the
timeline can never drift from the real records.

Entries live in a ``medical_records`` table in the same SQLite
file (``hospital.db``) as everything else, so they survive a
restart — but like the bills, discharge, lab, OPD/IPD and staff
tables, they are managed only here; ``Database.save()`` never
touches them. With no database path the store is purely
in-memory (used by the unit tests).
"""

import datetime
import os
import sqlite3
import threading

RECORD_TYPES = ("Consultation", "Diagnosis", "Lab Review",
                "Prescription Note", "Follow-up", "Procedure", "Other")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS medical_records(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    doctor_name TEXT NOT NULL,
    date TEXT NOT NULL,
    record_type TEXT NOT NULL DEFAULT 'Consultation',
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    apt_id TEXT,
    opd_visit_id INTEGER,
    created_by TEXT,
    created_at TEXT,
    updated_at TEXT
);
"""


def _now():
    """Local timestamp, second precision — when it happened."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _today():
    return datetime.date.today().isoformat()


def _validate_date(value, field="Date"):
    """A YYYY-MM-DD date string, or a ValueError with a plain message."""
    try:
        datetime.date.fromisoformat(str(value).strip())
    except (ValueError, AttributeError):
        raise ValueError(
            f"{field} must be a date like 2026-11-29 (YYYY-MM-DD).")
    return str(value).strip()


class MedicalRecordStore:
    """Clinical record entries in memory, saved to SQLite when a
    database path is given.

    One persistent connection (``check_same_thread=False``) guarded by
    a lock, like Billing, StatusHistory, DischargeStore, LabStore,
    OPDIPDStore and StaffStore — the threaded web server shares one
    store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.records = {}  # record id -> record dict
        self.next_id = 1
        if self.path is not None:
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            with self._lock:
                self._conn.executescript(_SCHEMA)
                self._conn.commit()
                self._load()

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ------------------------------------------------------------ load
    def _load(self):
        """Rebuild the in-memory records from the database file."""
        self.records = {}
        self.next_id = 1
        for (rid, pid, pname, doc_id, doc_name, date, record_type,
             title, details, apt_id, opd_visit_id, created_by,
             created_at, updated_at) in self._conn.execute(
                "SELECT id, patient_id, patient_name, doctor_id,"
                " doctor_name, date, record_type, title, details,"
                " apt_id, opd_visit_id, created_by, created_at,"
                " updated_at FROM medical_records ORDER BY id"):
            self.records[rid] = {
                "id": rid, "patient_id": pid, "patient_name": pname,
                "doctor_id": doc_id, "doctor_name": doc_name,
                "date": date, "record_type": record_type,
                "title": title, "details": details, "apt_id": apt_id,
                "opd_visit_id": opd_visit_id,
                "created_by": created_by, "created_at": created_at,
                "updated_at": updated_at,
            }
            self.next_id = max(self.next_id, rid + 1)

    # ------------------------------------------------------------ save
    def _insert(self, record):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO medical_records(id, patient_id, patient_name,"
            " doctor_id, doctor_name, date, record_type, title,"
            " details, apt_id, opd_visit_id, created_by, created_at,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?)",
            (record["id"], record["patient_id"],
             record["patient_name"], record["doctor_id"],
             record["doctor_name"], record["date"],
             record["record_type"], record["title"],
             record["details"], record["apt_id"],
             record["opd_visit_id"], record["created_by"],
             record["created_at"], record["updated_at"]),
        )
        self._conn.commit()

    def _update(self, record):
        """Write back one record after an edit."""
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE medical_records SET date = ?, record_type = ?,"
            " title = ?, details = ?, apt_id = ?, opd_visit_id = ?,"
            " updated_at = ? WHERE id = ?",
            (record["date"], record["record_type"], record["title"],
             record["details"], record["apt_id"],
             record["opd_visit_id"], record["updated_at"],
             record["id"]),
        )
        self._conn.commit()

    def _delete(self, record_id):
        if self._conn is None:
            return
        self._conn.execute(
            "DELETE FROM medical_records WHERE id = ?", (record_id,))
        self._conn.commit()

    # ------------------------------------------------------------ add
    def add_record(self, patient_id, patient_name, doctor_id,
                   doctor_name, record_type, title, details,
                   apt_id=None, opd_visit_id=None, date=None,
                   created_by=None):
        """Add a clinical record entry for a patient. The title and
        the details are both required (an empty title or empty
        details raises ValueError); the type must be one of the
        record types and the date a YYYY-MM-DD date (blank means
        today). ``apt_id`` / ``opd_visit_id`` are optional links to
        one appointment / OPD visit (checked by the caller in
        Hospital). Returns the stored record."""
        if not patient_name or not str(patient_name).strip():
            raise ValueError("Patient name is required.")
        if not doctor_name or not str(doctor_name).strip():
            raise ValueError("Doctor name is required.")
        if record_type not in RECORD_TYPES:
            raise ValueError(
                "Record type must be one of: "
                + ", ".join(RECORD_TYPES) + ".")
        title = str(title or "").strip()
        if not title:
            raise ValueError("Record title is required.")
        details = str(details or "").strip()
        if not details:
            raise ValueError("Record details are required.")
        date = _validate_date(date, "Date") \
            if date not in (None, "") else _today()
        if opd_visit_id is not None:
            if isinstance(opd_visit_id, bool) \
                    or not isinstance(opd_visit_id, int):
                raise ValueError("OPD visit ID must be a whole number.")
        record = {
            "id": self.next_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "date": date,
            "record_type": record_type,
            "title": title,
            "details": details,
            "apt_id": (str(apt_id).strip() if apt_id else None),
            "opd_visit_id": opd_visit_id,
            "created_by": created_by,
            "created_at": _now(),
            "updated_at": _now(),
        }
        with self._lock:
            self.records[record["id"]] = record
            self.next_id += 1
            self._insert(record)
        return self.get_record(record["id"])

    def get_record(self, record_id):
        """One clinical record (a copy — callers cannot change the
        stored one), or None."""
        record = self.records.get(record_id)
        return dict(record) if record is not None else None

    def list_records(self, patient_id=None, doctor_id=None,
                     record_type=None, q=None):
        """All clinical records in id order, optionally filtered by
        patient / doctor / type and a search string (part of the
        title or the details, case-insensitive)."""
        out = []
        needle = str(q or "").strip().lower()
        for record in sorted(self.records.values(),
                             key=lambda r: r["id"]):
            if patient_id is not None \
                    and record["patient_id"] != patient_id:
                continue
            if doctor_id is not None \
                    and record["doctor_id"] != doctor_id:
                continue
            if record_type is not None \
                    and record["record_type"] != record_type:
                continue
            if needle and needle not in record["title"].lower() \
                    and needle not in (record["details"] or "").lower():
                continue
            out.append(dict(record))
        return out

    # ------------------------------------------------------------ edit
    def update_record(self, record_id, **fields):
        """Edit a clinical record — only the given fields change,
        the ID, patient and doctor never change. Each given field
        is validated the same way as on add (bad type / date /
        empty title / details raises ValueError). Unknown fields
        are ignored. Returns the updated record."""
        with self._lock:
            record = self.records.get(record_id)
            if record is None:
                raise ValueError("Medical record not found.")
            if "record_type" in fields:
                if fields["record_type"] not in RECORD_TYPES:
                    raise ValueError(
                        "Record type must be one of: "
                        + ", ".join(RECORD_TYPES) + ".")
                record["record_type"] = fields["record_type"]
            if "title" in fields:
                title = str(fields["title"] or "").strip()
                if not title:
                    raise ValueError("Record title is required.")
                record["title"] = title
            if "details" in fields:
                details = str(fields["details"] or "").strip()
                if not details:
                    raise ValueError("Record details are required.")
                record["details"] = details
            if "date" in fields:
                record["date"] = _validate_date(fields["date"], "Date")
            if "apt_id" in fields:
                record["apt_id"] = (
                    str(fields["apt_id"]).strip()
                    if fields["apt_id"] else None)
            if "opd_visit_id" in fields:
                opd_visit_id = fields["opd_visit_id"]
                if opd_visit_id is not None:
                    if isinstance(opd_visit_id, bool) \
                            or not isinstance(opd_visit_id, int):
                        raise ValueError(
                            "OPD visit ID must be a whole number.")
                record["opd_visit_id"] = opd_visit_id
            record["updated_at"] = _now()
            self._update(record)
        return self.get_record(record_id)

    # ------------------------------------------------------------ delete
    def delete_record(self, record_id):
        """Delete a clinical record entry — only that entry goes
        away; it never touches the patient, appointments, lab
        orders, prescriptions or anything else (the timeline is
        built from the real data, so it simply stops showing the
        entry). Returns the deleted record, or None when there is
        no such record."""
        with self._lock:
            record = self.records.get(record_id)
            if record is None:
                return None
            del self.records[record_id]
            self._delete(record_id)
        return dict(record)
