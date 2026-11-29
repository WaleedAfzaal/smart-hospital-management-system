"""OPD / IPD management for the Hospital Management System.

Step 15 of the improvement plan: walk-in outpatient visits and
inpatient admissions — the two halves of the dashboard's "OPD / IPD
Management" entry (the "Soon" badge for it is gone after this step;
Staff and Medical Records stay "Soon").

An **OPD visit** is a walk-in outpatient visit: the patient comes,
sees a doctor and goes home the same day — no bed, no appointment
needed (though a visit CAN be linked to an appointment by its APT ID
when it comes from one). It moves ``Waiting -> In Consultation ->
Completed`` and can be ``Cancelled`` from Waiting or In Consultation
(never from Completed). The consultation fee is the doctor's fee,
frozen into the visit when it is registered, so later fee changes
never rewrite what a patient was charged. A Completed visit can be
billed — the bill is made the same way as for an appointment (see
``Hospital.generate_opd_bill`` in hospital.py): the first line is the
consultation fee, and the visit's bill token is ``OPD-<visit id>``,
so the one-bill-per-token rule refuses a second bill for the same
visit.

An **IPD admission** is an inpatient stay: the patient is admitted
to a bed and stays. It carries the bed number, a ward label (simple
text — "Male", "Female", "Children", "ICU" or "General"; the full
ward system with per-ward capacities is a later ideas-list item),
the admission date/time, the reason / diagnosis and who admitted
them. Admitting needs a FREE bed (the bed check lives in
``Hospital.admit_patient`` — this store only records the admission),
and a patient who is already admitted cannot be admitted again.
Discharge goes through the existing Step 13 flow
(``Hospital.discharge_patient``): discharging an admitted patient
marks the admission ``Discharged``, records the Step 13 discharge id
on it and frees the bed.

Both live in ``opd_visits`` / ``ipd_admissions`` tables in the same
SQLite file (``hospital.db``) as everything else, so they survive a
restart — but like the bills, discharge and lab tables, they are
managed only here; ``Database.save()`` never touches them. With no
database path the store is purely in-memory (used by the unit
tests).
"""

import datetime
import os
import sqlite3
import threading

OPD_VISIT_STATUSES = ("Waiting", "In Consultation", "Completed",
                      "Cancelled")

IPD_ADMISSION_STATUSES = ("Admitted", "Discharged")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS opd_visits(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    doctor_name TEXT NOT NULL,
    apt_id TEXT,
    date TEXT NOT NULL,
    time TEXT,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Waiting',
    fee INTEGER NOT NULL DEFAULT 0,
    bill_id INTEGER,
    created_by TEXT,
    started_by TEXT,
    started_at TEXT,
    completed_by TEXT,
    completed_at TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS ipd_admissions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    doctor_name TEXT NOT NULL,
    bed_no INTEGER NOT NULL,
    ward TEXT NOT NULL DEFAULT 'General',
    admission_date TEXT NOT NULL,
    admitted_at TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Admitted',
    discharged_at TEXT,
    discharge_id INTEGER,
    admitted_by TEXT
);
"""


def _now():
    """Local timestamp, second precision — when it happened."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _today():
    return datetime.date.today().isoformat()


class OPDIPDStore:
    """OPD visits + IPD admissions in memory, saved to SQLite when
    a database path is given.

    One persistent connection (``check_same_thread=False``) guarded by
    a lock, like Billing, StatusHistory, DischargeStore and
    LabStore — the threaded web server shares one store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.visits = {}      # visit id -> visit dict
        self.admissions = {}  # admission id -> admission dict
        self.next_visit_id = 1
        self.next_admission_id = 1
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
        self.visits, self.admissions = {}, {}
        self.next_visit_id = 1
        self.next_admission_id = 1
        for (vid, pid, pname, doc_id, doc_name, apt_id, date, time,
             reason, status, fee, bill_id, created_by, started_by,
             started_at, completed_by, completed_at, cancelled_by,
             cancelled_at) in self._conn.execute(
                "SELECT id, patient_id, patient_name, doctor_id,"
                " doctor_name, apt_id, date, time, reason, status, fee,"
                " bill_id, created_by, started_by, started_at,"
                " completed_by, completed_at, cancelled_by, cancelled_at"
                " FROM opd_visits ORDER BY id"):
            self.visits[vid] = {
                "id": vid, "patient_id": pid, "patient_name": pname,
                "doctor_id": doc_id, "doctor_name": doc_name,
                "apt_id": apt_id, "date": date, "time": time,
                "reason": reason, "status": status, "fee": fee,
                "bill_id": bill_id, "created_by": created_by,
                "started_by": started_by, "started_at": started_at,
                "completed_by": completed_by,
                "completed_at": completed_at,
                "cancelled_by": cancelled_by,
                "cancelled_at": cancelled_at,
            }
            self.next_visit_id = max(self.next_visit_id, vid + 1)
        for (aid, pid, pname, doc_id, doc_name, bed_no, ward,
             admission_date, admitted_at, reason, status,
             discharged_at, discharge_id, admitted_by) in \
                self._conn.execute(
                    "SELECT id, patient_id, patient_name, doctor_id,"
                    " doctor_name, bed_no, ward, admission_date,"
                    " admitted_at, reason, status, discharged_at,"
                    " discharge_id, admitted_by FROM ipd_admissions"
                    " ORDER BY id"):
            self.admissions[aid] = {
                "id": aid, "patient_id": pid, "patient_name": pname,
                "doctor_id": doc_id, "doctor_name": doc_name,
                "bed_no": bed_no, "ward": ward,
                "admission_date": admission_date,
                "admitted_at": admitted_at, "reason": reason,
                "status": status, "discharged_at": discharged_at,
                "discharge_id": discharge_id,
                "admitted_by": admitted_by,
            }
            self.next_admission_id = max(self.next_admission_id, aid + 1)

    # ------------------------------------------------------------ save
    def _insert_visit(self, visit):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO opd_visits(id, patient_id, patient_name,"
            " doctor_id, doctor_name, apt_id, date, time, reason,"
            " status, fee, bill_id, created_by, started_by, started_at,"
            " completed_by, completed_at, cancelled_by, cancelled_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?)",
            (visit["id"], visit["patient_id"], visit["patient_name"],
             visit["doctor_id"], visit["doctor_name"], visit["apt_id"],
             visit["date"], visit["time"], visit["reason"],
             visit["status"], visit["fee"], visit["bill_id"],
             visit["created_by"], visit["started_by"],
             visit["started_at"], visit["completed_by"],
             visit["completed_at"], visit["cancelled_by"],
             visit["cancelled_at"]),
        )
        self._conn.commit()

    def _update_visit(self, visit):
        """Write back one visit's status + bill fields after a
        start / complete / cancel / bill."""
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE opd_visits SET status = ?, bill_id = ?,"
            " started_by = ?, started_at = ?, completed_by = ?,"
            " completed_at = ?, cancelled_by = ?, cancelled_at = ?"
            " WHERE id = ?",
            (visit["status"], visit["bill_id"], visit["started_by"],
             visit["started_at"], visit["completed_by"],
             visit["completed_at"], visit["cancelled_by"],
             visit["cancelled_at"], visit["id"]),
        )
        self._conn.commit()

    def _insert_admission(self, adm):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO ipd_admissions(id, patient_id, patient_name,"
            " doctor_id, doctor_name, bed_no, ward, admission_date,"
            " admitted_at, reason, status, discharged_at, discharge_id,"
            " admitted_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?)",
            (adm["id"], adm["patient_id"], adm["patient_name"],
             adm["doctor_id"], adm["doctor_name"], adm["bed_no"],
             adm["ward"], adm["admission_date"], adm["admitted_at"],
             adm["reason"], adm["status"], adm["discharged_at"],
             adm["discharge_id"], adm["admitted_by"]),
        )
        self._conn.commit()

    def _update_admission(self, adm):
        """Write back one admission's status after a discharge."""
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE ipd_admissions SET status = ?, discharged_at = ?,"
            " discharge_id = ? WHERE id = ?",
            (adm["status"], adm["discharged_at"], adm["discharge_id"],
             adm["id"]),
        )
        self._conn.commit()

    def set_admission_ward(self, admission_id, ward):
        """Rewrite one admission's ward label — used by the Step 18
        migration, which normalises an old free-text label ('Male')
        to its bed's ward name ('Male Ward') when they match.
        Returns the updated admission, or None when there is no
        such admission."""
        with self._lock:
            adm = self.admissions.get(admission_id)
            if adm is None:
                return None
            adm["ward"] = ward
            if self._conn is not None:
                self._conn.execute(
                    "UPDATE ipd_admissions SET ward = ? WHERE id = ?",
                    (ward, admission_id),
                )
                self._conn.commit()
        return self.get_admission(admission_id)

    # ------------------------------------------------------------ OPD visits
    def register_visit(self, patient_id, patient_name, doctor_id,
                       doctor_name, reason, apt_id=None, date=None,
                       time=None, fee=0, created_by=None):
        """Register a walk-in OPD visit. The visit starts Waiting;
        the consultation fee is the doctor's fee, frozen here so
        later fee changes never rewrite it. ``reason`` (the
        complaint) is required. Returns the stored visit."""
        if not patient_name or not str(patient_name).strip():
            raise ValueError("Patient name is required.")
        if not doctor_name or not str(doctor_name).strip():
            raise ValueError("Doctor name is required.")
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Reason / complaint is required.")
        if isinstance(fee, bool) or not isinstance(fee, int) or fee < 0:
            raise ValueError("Fee must be a whole number of rupees (0 or more).")
        visit = {
            "id": self.next_visit_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "apt_id": (str(apt_id).strip() if apt_id else None),
            "date": date or _today(),
            "time": (str(time).strip() if time else None),
            "reason": reason,
            "status": "Waiting",
            "fee": fee,
            "bill_id": None,
            "created_by": created_by,
            "started_by": None,
            "started_at": None,
            "completed_by": None,
            "completed_at": None,
            "cancelled_by": None,
            "cancelled_at": None,
        }
        with self._lock:
            self.visits[visit["id"]] = visit
            self.next_visit_id += 1
            self._insert_visit(visit)
        return self.get_visit(visit["id"])

    def get_visit(self, visit_id):
        """One OPD visit (a copy — callers cannot change the stored
        one), or None."""
        visit = self.visits.get(visit_id)
        return dict(visit) if visit is not None else None

    def list_visits(self, patient_id=None, doctor_id=None, status=None,
                    date=None):
        """All OPD visits in id order, optionally filtered by
        patient, doctor, status or date."""
        out = []
        for visit in sorted(self.visits.values(), key=lambda v: v["id"]):
            if patient_id is not None \
                    and visit["patient_id"] != patient_id:
                continue
            if doctor_id is not None \
                    and visit["doctor_id"] != doctor_id:
                continue
            if status is not None and visit["status"] != status:
                continue
            if date is not None and visit["date"] != date:
                continue
            out.append(dict(visit))
        return out

    def start_visit(self, visit_id, started_by=None):
        """Start the consultation (Waiting -> In Consultation).
        Raises ValueError if the visit does not exist or is not
        waiting. Returns the updated visit."""
        with self._lock:
            visit = self.visits.get(visit_id)
            if visit is None:
                raise ValueError("OPD visit not found.")
            if visit["status"] != "Waiting":
                raise ValueError(
                    "Only a Waiting visit can be started — this one"
                    f" is {visit['status']}.")
            visit["status"] = "In Consultation"
            visit["started_by"] = started_by
            visit["started_at"] = _now()
            self._update_visit(visit)
        return self.get_visit(visit_id)

    def complete_visit(self, visit_id, completed_by=None):
        """Finish the consultation (In Consultation -> Completed).
        Raises ValueError if the visit does not exist or is not in
        consultation. Returns the updated visit."""
        with self._lock:
            visit = self.visits.get(visit_id)
            if visit is None:
                raise ValueError("OPD visit not found.")
            if visit["status"] != "In Consultation":
                raise ValueError(
                    "Only a visit in consultation can be completed —"
                    f" this one is {visit['status']}.")
            visit["status"] = "Completed"
            visit["completed_by"] = completed_by
            visit["completed_at"] = _now()
            self._update_visit(visit)
        return self.get_visit(visit_id)

    def cancel_visit(self, visit_id, cancelled_by=None):
        """Cancel a visit (Waiting or In Consultation -> Cancelled).
        A Completed visit can never be cancelled, and a Cancelled
        visit stays cancelled. Returns the updated visit."""
        with self._lock:
            visit = self.visits.get(visit_id)
            if visit is None:
                raise ValueError("OPD visit not found.")
            if visit["status"] == "Completed":
                raise ValueError(
                    "A completed visit cannot be cancelled.")
            if visit["status"] == "Cancelled":
                raise ValueError("This visit is already cancelled.")
            visit["status"] = "Cancelled"
            visit["cancelled_by"] = cancelled_by
            visit["cancelled_at"] = _now()
            self._update_visit(visit)
        return self.get_visit(visit_id)

    def set_visit_bill(self, visit_id, bill_id):
        """Record the bill made for a visit (set by Hospital after
        the bill is created). Returns the updated visit."""
        with self._lock:
            visit = self.visits.get(visit_id)
            if visit is None:
                raise ValueError("OPD visit not found.")
            visit["bill_id"] = bill_id
            self._update_visit(visit)
        return self.get_visit(visit_id)

    # ------------------------------------------------------------ IPD admissions
    def admit(self, patient_id, patient_name, doctor_id, doctor_name,
              bed_no, ward="General", reason="", admitted_by=None,
              admission_date=None):
        """Admit a patient to a bed. The bed-occupancy and
        already-admitted checks live in Hospital.admit_patient —
        this only records the admission. ``ward`` is a simple label
        (blank means General). Returns the stored admission."""
        if not patient_name or not str(patient_name).strip():
            raise ValueError("Patient name is required.")
        if not doctor_name or not str(doctor_name).strip():
            raise ValueError("Doctor name is required.")
        if not isinstance(bed_no, int) or isinstance(bed_no, bool):
            raise ValueError("Bed number must be a whole number.")
        adm = {
            "id": self.next_admission_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "bed_no": bed_no,
            "ward": (str(ward or "").strip() or "General"),
            "admission_date": admission_date or _today(),
            "admitted_at": _now(),
            "reason": str(reason or "").strip(),
            "status": "Admitted",
            "discharged_at": None,
            "discharge_id": None,
            "admitted_by": admitted_by,
        }
        with self._lock:
            self.admissions[adm["id"]] = adm
            self.next_admission_id += 1
            self._insert_admission(adm)
        return self.get_admission(adm["id"])

    def get_admission(self, admission_id):
        """One IPD admission (a copy), or None."""
        adm = self.admissions.get(admission_id)
        return dict(adm) if adm is not None else None

    def list_admissions(self, patient_id=None, doctor_id=None,
                        status=None):
        """All IPD admissions in id order, optionally filtered by
        patient, doctor or status."""
        out = []
        for adm in sorted(self.admissions.values(),
                          key=lambda a: a["id"]):
            if patient_id is not None \
                    and adm["patient_id"] != patient_id:
                continue
            if doctor_id is not None \
                    and adm["doctor_id"] != doctor_id:
                continue
            if status is not None and adm["status"] != status:
                continue
            out.append(dict(adm))
        return out

    def active_admission_for_patient(self, patient_id):
        """The patient's current (Admitted) admission, or None."""
        for adm in sorted(self.admissions.values(),
                          key=lambda a: a["id"]):
            if adm["patient_id"] == patient_id \
                    and adm["status"] == "Admitted":
                return dict(adm)
        return None

    def close_admission_for_patient(self, patient_id, discharge_id=None):
        """Mark the patient's active admission Discharged — called
        from the Step 13 discharge flow (and when a patient is
        deleted, so no admission is left open for a patient who no
        longer exists). Records when it closed and the Step 13
        discharge id when there is one. Returns the closed
        admission, or None when the patient has no active one."""
        with self._lock:
            adm = self.active_admission_for_patient(patient_id)
            if adm is None:
                return None
            stored = self.admissions[adm["id"]]
            stored["status"] = "Discharged"
            stored["discharged_at"] = _now()
            stored["discharge_id"] = discharge_id
            self._update_admission(stored)
        return self.get_admission(adm["id"])
