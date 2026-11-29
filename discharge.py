"""Discharge + prescriptions for the Hospital Management System.

Step 13 of the improvement plan: a patient can be discharged (their
bed frees up at once) and a doctor can write a prescription — a list
of medicines with dose, timing and duration — which the pharmacy then
serves against (dispenses).

A **discharge** records who left, when, from which bed (if any), why,
and who discharged them. Discharging a patient who occupies no bed is
still allowed — it is recorded as a discharge from care, with no bed
to free. The patient keeps their record, notes, appointments, bills
and prescriptions; only the bed is freed and nothing else is removed.
Unpaid bills never block a discharge — they are shown as a warning
instead (see ``Hospital.discharge_patient`` in hospital.py).

A **prescription** belongs to one patient and one prescribing doctor,
optionally to one appointment (its APT ID). Its medicines are line
items: medicine name, dose, timing/frequency, duration in days and
optional notes. A prescription is ``Active`` until every item has
been dispensed — then it is ``Dispensed``. Items can also be
dispensed one by one (a partial dispense keeps the prescription
Active, with the dispensed items marked), so the pharmacy can hand
out what is in stock now and the rest later.

Both live in ``discharges`` / ``prescriptions`` / ``prescription_items``
tables in the same SQLite file (``hospital.db``) as everything else,
so they survive a restart — but like the bills and status-history
tables, they are managed only here; ``Database.save()`` never
touches them. With no database path the store is purely in-memory
(used by the unit tests).

Discharge records are an audit trail like status history: rows are
only ever appended, never edited or deleted — not even when the
patient is deleted later (the record keeps the patient name it was
made with).
"""

import datetime
import os
import sqlite3
import threading

_SCHEMA = """
CREATE TABLE IF NOT EXISTS discharges(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    bed_no INTEGER,
    reason TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    discharged_by TEXT NOT NULL,
    discharged_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prescriptions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    doctor_name TEXT NOT NULL,
    apt_id TEXT,
    date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Active',
    dispensed_by TEXT,
    dispensed_at TEXT,
    prescribed_by TEXT
);
CREATE TABLE IF NOT EXISTS prescription_items(
    prescription_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    medicine TEXT NOT NULL,
    dose TEXT NOT NULL,
    timing TEXT NOT NULL,
    duration TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    dispensed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (prescription_id, position)
);
"""


def _now():
    """Local timestamp, second precision — when it happened."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _today():
    return datetime.date.today().isoformat()


def _clean_item(item):
    """One medicine line item, cleaned — or a ValueError with a plain
    message. Medicine, dose, timing and duration are all required;
    notes are optional."""
    if not isinstance(item, dict):
        raise ValueError("Each medicine must be an object with medicine, dose, timing and duration.")
    medicine = str(item.get("medicine") or "").strip()
    dose = str(item.get("dose") or "").strip()
    timing = str(item.get("timing") or "").strip()
    duration = str(item.get("duration") or "").strip()
    notes = str(item.get("notes") or "").strip()
    if not medicine:
        raise ValueError("Medicine name is required.")
    if not dose:
        raise ValueError("Dose is required for every medicine.")
    if not timing:
        raise ValueError("Timing is required for every medicine.")
    if not duration:
        raise ValueError("Duration is required for every medicine.")
    return {"medicine": medicine, "dose": dose, "timing": timing,
            "duration": duration, "notes": notes, "dispensed": False}


class DischargeStore:
    """Discharges + prescriptions in memory, saved to SQLite when a
    database path is given.

    One persistent connection (``check_same_thread=False``) guarded by
    a lock, like Billing and StatusHistory — the threaded web server
    shares one store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.discharges = {}     # discharge id -> discharge dict
        self.prescriptions = {}  # prescription id -> prescription dict
        self.next_discharge_id = 1
        self.next_prescription_id = 1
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
        self.discharges, self.prescriptions = {}, {}
        self.next_discharge_id = 1
        self.next_prescription_id = 1
        for (did, pid, pname, bed_no, reason, notes, by, at) in \
                self._conn.execute(
                    "SELECT id, patient_id, patient_name, bed_no, reason,"
                    " notes, discharged_by, discharged_at FROM discharges"
                    " ORDER BY id"):
            self.discharges[did] = {
                "id": did, "patient_id": pid, "patient_name": pname,
                "bed_no": bed_no, "reason": reason, "notes": notes,
                "discharged_by": by, "discharged_at": at,
            }
            self.next_discharge_id = max(self.next_discharge_id, did + 1)
        for (rid, pid, pname, doc_id, doc_name, apt_id, date, status,
             disp_by, disp_at, pres_by) in self._conn.execute(
                "SELECT id, patient_id, patient_name, doctor_id,"
                " doctor_name, apt_id, date, status, dispensed_by,"
                " dispensed_at, prescribed_by FROM prescriptions ORDER BY id"):
            items = [
                {"medicine": medicine, "dose": dose, "timing": timing,
                 "duration": duration, "notes": notes,
                 "dispensed": bool(dispensed)}
                for medicine, dose, timing, duration, notes, dispensed in
                self._conn.execute(
                    "SELECT medicine, dose, timing, duration, notes,"
                    " dispensed FROM prescription_items"
                    " WHERE prescription_id = ? ORDER BY position",
                    (rid,))]
            self.prescriptions[rid] = {
                "id": rid, "patient_id": pid, "patient_name": pname,
                "doctor_id": doc_id, "doctor_name": doc_name,
                "apt_id": apt_id, "date": date, "items": items,
                "status": status, "dispensed_by": disp_by,
                "dispensed_at": disp_at, "prescribed_by": pres_by,
            }
            self.next_prescription_id = max(self.next_prescription_id,
                                            rid + 1)

    # ------------------------------------------------------------ save
    def _insert_discharge(self, record):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO discharges(id, patient_id, patient_name, bed_no,"
            " reason, notes, discharged_by, discharged_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (record["id"], record["patient_id"], record["patient_name"],
             record["bed_no"], record["reason"], record["notes"],
             record["discharged_by"], record["discharged_at"]),
        )
        self._conn.commit()

    def _insert_prescription(self, rx):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO prescriptions(id, patient_id, patient_name,"
            " doctor_id, doctor_name, apt_id, date, status, dispensed_by,"
            " dispensed_at, prescribed_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rx["id"], rx["patient_id"], rx["patient_name"],
             rx["doctor_id"], rx["doctor_name"], rx["apt_id"],
             rx["date"], rx["status"], rx["dispensed_by"],
             rx["dispensed_at"], rx["prescribed_by"]),
        )
        for pos, item in enumerate(rx["items"]):
            self._conn.execute(
                "INSERT INTO prescription_items(prescription_id, position,"
                " medicine, dose, timing, duration, notes, dispensed)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (rx["id"], pos, item["medicine"], item["dose"],
                 item["timing"], item["duration"], item["notes"],
                 1 if item["dispensed"] else 0),
            )
        self._conn.commit()

    def _update_dispense(self, rx):
        """Write back one prescription's items + status after a dispense."""
        if self._conn is None:
            return
        for pos, item in enumerate(rx["items"]):
            self._conn.execute(
                "UPDATE prescription_items SET dispensed = ?"
                " WHERE prescription_id = ? AND position = ?",
                (1 if item["dispensed"] else 0, rx["id"], pos),
            )
        self._conn.execute(
            "UPDATE prescriptions SET status = ?, dispensed_by = ?,"
            " dispensed_at = ? WHERE id = ?",
            (rx["status"], rx["dispensed_by"], rx["dispensed_at"],
             rx["id"]),
        )
        self._conn.commit()

    # ------------------------------------------------------------ discharge
    def record_discharge(self, patient_id, patient_name, bed_no, reason,
                         notes, discharged_by):
        """Append one discharge record and return it.

        ``bed_no`` is the 1-based bed that was freed, or None when
        the patient occupied no bed (a discharge from care).
        """
        record = {
            "id": self.next_discharge_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "bed_no": bed_no,
            "reason": (reason or "").strip(),
            "notes": (notes or "").strip(),
            "discharged_by": discharged_by,
            "discharged_at": _now(),
        }
        with self._lock:
            self.discharges[record["id"]] = record
            self.next_discharge_id += 1
            self._insert_discharge(record)
        return dict(record)

    def discharge_history(self, patient_id):
        """All discharges for one patient, NEWEST first (the latest
        discharge is what the patient page shows first)."""
        rows = [dict(r) for r in self.discharges.values()
                if r["patient_id"] == patient_id]
        rows.sort(key=lambda r: r["id"], reverse=True)
        return rows

    def latest_discharge(self, patient_id):
        """The most recent discharge for one patient, or None."""
        rows = self.discharge_history(patient_id)
        return rows[0] if rows else None

    # ------------------------------------------------------------ prescriptions
    def create_prescription(self, patient_id, patient_name, doctor_id,
                            doctor_name, items, apt_id=None, date=None,
                            prescribed_by=None):
        """Write a prescription. ``items`` is a list of medicine dicts
        (medicine, dose, timing, duration, optional notes) — at least
        one is required. Returns the stored prescription (with items).
        """
        if not patient_name or not str(patient_name).strip():
            raise ValueError("Patient name is required.")
        if not doctor_name or not str(doctor_name).strip():
            raise ValueError("Doctor name is required.")
        if not items or not isinstance(items, list):
            raise ValueError(
                "At least one medicine is required on a prescription.")
        cleaned = [_clean_item(item) for item in items]
        rx = {
            "id": self.next_prescription_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "apt_id": (str(apt_id).strip() if apt_id else None),
            "date": date or _today(),
            "items": cleaned,
            "status": "Active",
            "dispensed_by": None,
            "dispensed_at": None,
            "prescribed_by": prescribed_by,
        }
        with self._lock:
            self.prescriptions[rx["id"]] = rx
            self.next_prescription_id += 1
            self._insert_prescription(rx)
        return self.get_prescription(rx["id"])

    def get_prescription(self, prescription_id):
        """One prescription (a copy — callers cannot change the stored
        one), or None."""
        rx = self.prescriptions.get(prescription_id)
        if rx is None:
            return None
        return {
            "id": rx["id"], "patient_id": rx["patient_id"],
            "patient_name": rx["patient_name"],
            "doctor_id": rx["doctor_id"],
            "doctor_name": rx["doctor_name"], "apt_id": rx["apt_id"],
            "date": rx["date"],
            "items": [dict(item) for item in rx["items"]],
            "status": rx["status"],
            "dispensed_by": rx["dispensed_by"],
            "dispensed_at": rx["dispensed_at"],
            "prescribed_by": rx.get("prescribed_by"),
            "dispensed_count": sum(1 for i in rx["items"]
                                   if i["dispensed"]),
            "total_items": len(rx["items"]),
        }

    def list_prescriptions(self, patient_id=None, doctor_id=None,
                           status=None):
        """All prescriptions in id order, optionally filtered by
        patient, doctor or status."""
        out = []
        for rx in sorted(self.prescriptions.values(),
                         key=lambda r: r["id"]):
            if patient_id is not None and rx["patient_id"] != patient_id:
                continue
            if doctor_id is not None and rx["doctor_id"] != doctor_id:
                continue
            if status is not None and rx["status"] != status:
                continue
            out.append(self.get_prescription(rx["id"]))
        return out

    def dispense_prescription(self, prescription_id, dispensed_by,
                              positions=None):
        """Dispense a prescription at the pharmacy.

        ``positions`` is a list of 0-based item positions to dispense
        (None = every item NOT dispensed yet — so "dispense all" on a
        partly dispensed prescription finishes the rest instead of
        tripping over the items already handed out). When every item
        is dispensed the prescription becomes ``Dispensed`` (with
        who/when); a partial dispense leaves it ``Active`` with the
        dispensed items marked. Raises ValueError if the prescription
        does not exist, is already fully dispensed, or a position is
        invalid — and a double dispense of an already-dispensed item
        is refused too (nothing changes). Returns the updated
        prescription.
        """
        with self._lock:
            rx = self.prescriptions.get(prescription_id)
            if rx is None:
                raise ValueError("Prescription not found.")
            if rx["status"] == "Dispensed":
                raise ValueError(
                    "This prescription has already been dispensed.")
            if positions is None:
                # "Dispense all" means the items still waiting — a
                # partly dispensed prescription must not trip over
                # the items already handed out.
                positions = [pos for pos, item in enumerate(rx["items"])
                             if not item["dispensed"]]
            if not positions:
                raise ValueError("Nothing to dispense.")
            for pos in positions:
                if isinstance(pos, bool) or not isinstance(pos, int) \
                        or not 0 <= pos < len(rx["items"]):
                    raise ValueError(
                        "Invalid medicine number on this prescription.")
                if rx["items"][pos]["dispensed"]:
                    raise ValueError(
                        f"Medicine {pos + 1} ({rx['items'][pos]['medicine']})"
                        " has already been dispensed.")
            for pos in positions:
                rx["items"][pos]["dispensed"] = True
            if all(item["dispensed"] for item in rx["items"]):
                rx["status"] = "Dispensed"
                rx["dispensed_by"] = dispensed_by
                rx["dispensed_at"] = _now()
            self._update_dispense(rx)
        return self.get_prescription(prescription_id)
