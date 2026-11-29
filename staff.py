"""Staff management for the Hospital Management System.

Step 16 of the improvement plan: the non-doctor hospital staff —
doctors are already managed separately in Doctor Management, so
Staff is everyone else who keeps the hospital running: Nurse,
Receptionist, Pharmacist, Lab Technician, Ward Boy, Accountant,
Cleaner, Security, or Other.

A staff record carries the name, role (from that list), phone,
shift (Morning / Evening / Night / Rotating — a plain field, NOT
the doctor shift-rotation system), department / ward label (free
text with sensible suggestions: OPD, Emergency, ICU, General Ward,
Pharmacy, Lab), joining date (YYYY-MM-DD, blank means today),
monthly salary in Rs (optional, 0 = not set), status (Active /
On Leave / Left) and notes. A staff member who Left keeps their
record for history but no longer counts in the "active staff"
figures.

Staff live in a ``staff`` table in the same SQLite file
(``hospital.db``) as everything else, so they survive a restart —
but like the bills, discharge, lab and OPD/IPD tables, they are
managed only here; ``Database.save()`` never touches them. With no
database path the store is purely in-memory (used by the unit
tests). Deleting a staff member removes only that record — it
never touches patients, doctors, appointments or bills.
"""

import datetime
import os
import sqlite3
import threading

STAFF_ROLES = ("Nurse", "Receptionist", "Pharmacist", "Lab Technician",
               "Ward Boy", "Accountant", "Cleaner", "Security", "Other")

STAFF_SHIFTS = ("Morning", "Evening", "Night", "Rotating")

STAFF_STATUSES = ("Active", "On Leave", "Left")

STAFF_DEPARTMENTS = ("OPD", "Emergency", "ICU", "General Ward",
                     "Pharmacy", "Lab")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS staff(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    shift TEXT NOT NULL DEFAULT 'Morning',
    department TEXT NOT NULL DEFAULT '',
    joining_date TEXT NOT NULL,
    salary INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Active',
    notes TEXT NOT NULL DEFAULT '',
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


def _validate_date(value, field="Joining date"):
    """A YYYY-MM-DD date string, or a ValueError with a plain message."""
    try:
        datetime.date.fromisoformat(str(value).strip())
    except (ValueError, AttributeError):
        raise ValueError(
            f"{field} must be a date like 2026-11-29 (YYYY-MM-DD).")
    return str(value).strip()


def _validate_salary(value):
    """A whole number of rupees, 0 or more — booleans are refused
    (bool is a subclass of int)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            "Salary must be a whole number of rupees (0 or more).")
    return value


class StaffStore:
    """Non-doctor staff records in memory, saved to SQLite when a
    database path is given.

    One persistent connection (``check_same_thread=False``) guarded by
    a lock, like Billing, StatusHistory, DischargeStore, LabStore
    and OPDIPDStore — the threaded web server shares one store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.staff = {}  # staff id -> staff dict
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
        self.staff = {}
        self.next_id = 1
        for (sid, name, role, phone, shift, department, joining_date,
             salary, status, notes, created_by, created_at,
             updated_at) in self._conn.execute(
                "SELECT id, name, role, phone, shift, department,"
                " joining_date, salary, status, notes, created_by,"
                " created_at, updated_at FROM staff ORDER BY id"):
            self.staff[sid] = {
                "id": sid, "name": name, "role": role, "phone": phone,
                "shift": shift, "department": department,
                "joining_date": joining_date, "salary": salary,
                "status": status, "notes": notes,
                "created_by": created_by, "created_at": created_at,
                "updated_at": updated_at,
            }
            self.next_id = max(self.next_id, sid + 1)

    # ------------------------------------------------------------ save
    def _insert(self, member):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO staff(id, name, role, phone, shift, department,"
            " joining_date, salary, status, notes, created_by,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?)",
            (member["id"], member["name"], member["role"],
             member["phone"], member["shift"], member["department"],
             member["joining_date"], member["salary"], member["status"],
             member["notes"], member["created_by"], member["created_at"],
             member["updated_at"]),
        )
        self._conn.commit()

    def _update(self, member):
        """Write back one staff record after an edit or a status
        change."""
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE staff SET name = ?, role = ?, phone = ?, shift = ?,"
            " department = ?, joining_date = ?, salary = ?, status = ?,"
            " notes = ?, updated_at = ? WHERE id = ?",
            (member["name"], member["role"], member["phone"],
             member["shift"], member["department"],
             member["joining_date"], member["salary"], member["status"],
             member["notes"], member["updated_at"], member["id"]),
        )
        self._conn.commit()

    def _delete(self, staff_id):
        if self._conn is None:
            return
        self._conn.execute("DELETE FROM staff WHERE id = ?", (staff_id,))
        self._conn.commit()

    # ------------------------------------------------------------ add
    def add_staff(self, name, role, phone="", shift="Morning",
                  department="", joining_date=None, salary=0, notes="",
                  created_by=None):
        """Add a staff member. The name and a valid role are
        required; the shift must be one of the four shifts, the
        joining date a YYYY-MM-DD date (blank means today), and the
        salary a whole number of rupees (0 = not set). Returns the
        stored record."""
        name = str(name or "").strip()
        if not name:
            raise ValueError("Staff name is required.")
        if role not in STAFF_ROLES:
            raise ValueError(
                "Role must be one of: " + ", ".join(STAFF_ROLES) + ".")
        if shift not in STAFF_SHIFTS:
            raise ValueError(
                "Shift must be one of: " + ", ".join(STAFF_SHIFTS) + ".")
        joining_date = _validate_date(joining_date, "Joining date") \
            if joining_date not in (None, "") else _today()
        salary = _validate_salary(salary)
        member = {
            "id": self.next_id,
            "name": name,
            "role": role,
            "phone": str(phone or "").strip(),
            "shift": shift,
            "department": str(department or "").strip(),
            "joining_date": joining_date,
            "salary": salary,
            "status": "Active",
            "notes": str(notes or "").strip(),
            "created_by": created_by,
            "created_at": _now(),
            "updated_at": _now(),
        }
        with self._lock:
            self.staff[member["id"]] = member
            self.next_id += 1
            self._insert(member)
        return self.get_staff(member["id"])

    def get_staff(self, staff_id):
        """One staff record (a copy — callers cannot change the
        stored one), or None."""
        member = self.staff.get(staff_id)
        return dict(member) if member is not None else None

    def list_staff(self, role=None, shift=None, status=None,
                   department=None, q=None):
        """All staff in id order, optionally filtered by role /
        shift / status / department and a search string (part of
        the name or the notes, case-insensitive)."""
        out = []
        needle = str(q or "").strip().lower()
        for member in sorted(self.staff.values(), key=lambda m: m["id"]):
            if role is not None and member["role"] != role:
                continue
            if shift is not None and member["shift"] != shift:
                continue
            if status is not None and member["status"] != status:
                continue
            if department is not None \
                    and member["department"] != department:
                continue
            if needle and needle not in member["name"].lower() \
                    and needle not in (member["notes"] or "").lower():
                continue
            out.append(dict(member))
        return out

    # ------------------------------------------------------------ edit
    def update_staff(self, staff_id, **fields):
        """Edit a staff record — only the given fields change, the
        ID never changes. Each given field is validated the same
        way as on add (bad role / shift / status / date / salary
        raises ValueError). Unknown fields are ignored. Returns the
        updated record."""
        with self._lock:
            member = self.staff.get(staff_id)
            if member is None:
                raise ValueError("Staff member not found.")
            if "name" in fields:
                name = str(fields["name"] or "").strip()
                if not name:
                    raise ValueError("Staff name is required.")
                member["name"] = name
            if "role" in fields:
                if fields["role"] not in STAFF_ROLES:
                    raise ValueError(
                        "Role must be one of: "
                        + ", ".join(STAFF_ROLES) + ".")
                member["role"] = fields["role"]
            if "phone" in fields:
                member["phone"] = str(fields["phone"] or "").strip()
            if "shift" in fields:
                if fields["shift"] not in STAFF_SHIFTS:
                    raise ValueError(
                        "Shift must be one of: "
                        + ", ".join(STAFF_SHIFTS) + ".")
                member["shift"] = fields["shift"]
            if "department" in fields:
                member["department"] = str(
                    fields["department"] or "").strip()
            if "joining_date" in fields:
                member["joining_date"] = _validate_date(
                    fields["joining_date"], "Joining date")
            if "salary" in fields:
                member["salary"] = _validate_salary(fields["salary"])
            if "status" in fields:
                if fields["status"] not in STAFF_STATUSES:
                    raise ValueError(
                        "Status must be one of: "
                        + ", ".join(STAFF_STATUSES) + ".")
                member["status"] = fields["status"]
            if "notes" in fields:
                member["notes"] = str(fields["notes"] or "").strip()
            member["updated_at"] = _now()
            self._update(member)
        return self.get_staff(staff_id)

    def set_status(self, staff_id, status):
        """Change a staff member's status (Active / On Leave /
        Left). A member who Left keeps the record for history but
        no longer counts as active staff. Returns the updated
        record."""
        return self.update_staff(staff_id, status=status)

    # ------------------------------------------------------------ delete
    def delete_staff(self, staff_id):
        """Delete a staff record — only that record goes away; it
        never touches patients, doctors, appointments or bills.
        Returns the deleted record, or None when there is no such
        staff member."""
        with self._lock:
            member = self.staff.get(staff_id)
            if member is None:
                return None
            del self.staff[staff_id]
            self._delete(staff_id)
        return dict(member)

    # ------------------------------------------------------------ summary
    def summary(self):
        """Staff figures: total, active, on leave, left, and a
        per-role count (only roles that have staff)."""
        total = len(self.staff)
        active = sum(1 for m in self.staff.values()
                     if m["status"] == "Active")
        on_leave = sum(1 for m in self.staff.values()
                       if m["status"] == "On Leave")
        left = sum(1 for m in self.staff.values()
                   if m["status"] == "Left")
        per_role = {}
        for member in self.staff.values():
            per_role[member["role"]] = per_role.get(member["role"], 0) + 1
        return {"total": total, "active": active, "on_leave": on_leave,
                "left": left, "per_role": per_role}
