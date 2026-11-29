"""Ward system for the Hospital Management System.

Step 18 of the improvement plan (first of the ideas list): real
wards with their own beds. Until now there were just 10 flat beds
and a ward was only a simple text label on an IPD admission (Step
15) — now every bed belongs to exactly one ward, and a ward's
capacity is simply the count of its beds (there is no separate
capacity number that could disagree with the real bed count).

A ward carries a name, notes, who created it and when. Beds are
numbered hospital-wide and stay unique: a new bed gets the next
free number (the smallest positive number no bed uses right now),
so a removed bed's number can be used again. A bed can be moved
between wards or removed — but only while it is FREE (an occupied
bed can never be moved or removed; the Hospital wrapper enforces
that, because only it knows who occupies a bed). A ward can only
be deleted when it has no beds at all — Admin moves its beds out
(or removes them) first.

Default wards on a fresh install (10 beds, the same 10 the
hospital always had): General Ward 1-4, Male Ward 5-6, Female
Ward 7-8, Children Ward 9, ICU 10.

Wards live in ``wards`` + ``ward_beds`` tables in the same SQLite
file (``hospital.db``) as everything else, so they survive a
restart — but like the bills, discharge, lab, OPD/IPD, staff and
medical-record tables, they are managed only here;
``Database.save()`` never touches them. With no database path the
store is purely in-memory (used by the unit tests). Databases made
before this step are migrated on first load: the wards table is
empty, so the defaults are seeded and beds 1-10 are assigned to
them (the Hospital then normalises any old admission's ward label
to its bed's ward name when they match).
"""

import datetime
import os
import sqlite3
import threading

# (ward name, bed numbers) — the fresh-install split, 10 beds total.
DEFAULT_WARDS = (
    ("General Ward", (1, 2, 3, 4)),
    ("Male Ward", (5, 6)),
    ("Female Ward", (7, 8)),
    ("Children Ward", (9,)),
    ("ICU", (10,)),
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS wards(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_by TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS ward_beds(
    bed_no INTEGER PRIMARY KEY,
    ward_id INTEGER NOT NULL
);
"""


def _now():
    """Local timestamp, second precision — when it happened."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _norm_name(name):
    """A ward name for comparing: lowercased, with a trailing
    ' ward' stripped — so 'General' matches 'General Ward' and
    'ICU' matches 'ICU'."""
    name = str(name or "").strip().lower()
    if name.endswith(" ward"):
        name = name[:-5]
    return name


class WardStore:
    """Wards + which bed belongs to which ward, in memory, saved
    to SQLite when a database path is given.

    One persistent connection (``check_same_thread=False``) guarded
    by a lock, like Billing, StatusHistory, DischargeStore,
    LabStore, OPDIPDStore, StaffStore and MedicalRecordStore — the
    threaded web server shares one store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.wards = {}  # ward id -> ward dict (without beds)
        self.bed_ward = {}  # bed_no -> ward id
        self.next_id = 1
        # True when this run seeded the default wards (a fresh
        # install, or a database made before this step) — the
        # Hospital uses it to run the one-time admission-label
        # migration.
        self.seeded = False
        if self.path is not None:
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            with self._lock:
                self._conn.executescript(_SCHEMA)
                self._conn.commit()
                self._load()
        if not self.wards:
            self._seed_defaults()

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ------------------------------------------------------------ load
    def _load(self):
        """Rebuild the in-memory records from the database file."""
        self.wards = {}
        self.bed_ward = {}
        self.next_id = 1
        for (wid, name, notes, created_by, created_at) in \
                self._conn.execute(
                    "SELECT id, name, notes, created_by, created_at"
                    " FROM wards ORDER BY id"):
            self.wards[wid] = {
                "id": wid, "name": name, "notes": notes,
                "created_by": created_by, "created_at": created_at,
            }
            self.next_id = max(self.next_id, wid + 1)
        for (bed_no, ward_id) in self._conn.execute(
                "SELECT bed_no, ward_id FROM ward_beds ORDER BY bed_no"):
            self.bed_ward[bed_no] = ward_id

    def _seed_defaults(self):
        """Create the five default wards with beds 1-10 (see
        DEFAULT_WARDS) and save them when there is a database."""
        with self._lock:
            for name, bed_nos in DEFAULT_WARDS:
                ward = {
                    "id": self.next_id,
                    "name": name,
                    "notes": "",
                    "created_by": "system",
                    "created_at": _now(),
                }
                self.wards[ward["id"]] = ward
                self.next_id += 1
                self._insert_ward(ward)
                for bed_no in bed_nos:
                    self.bed_ward[bed_no] = ward["id"]
                    self._insert_bed(bed_no, ward["id"])
            self.seeded = True

    # ------------------------------------------------------------ save
    def _insert_ward(self, ward):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO wards(id, name, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (ward["id"], ward["name"], ward["notes"],
             ward["created_by"], ward["created_at"]),
        )
        self._conn.commit()

    def _update_ward(self, ward):
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE wards SET name = ?, notes = ? WHERE id = ?",
            (ward["name"], ward["notes"], ward["id"]),
        )
        self._conn.commit()

    def _delete_ward(self, ward_id):
        if self._conn is None:
            return
        self._conn.execute("DELETE FROM wards WHERE id = ?", (ward_id,))
        self._conn.commit()

    def _insert_bed(self, bed_no, ward_id):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO ward_beds(bed_no, ward_id) VALUES (?, ?)",
            (bed_no, ward_id),
        )
        self._conn.commit()

    def _update_bed(self, bed_no, ward_id):
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE ward_beds SET ward_id = ? WHERE bed_no = ?",
            (ward_id, bed_no),
        )
        self._conn.commit()

    def _delete_bed(self, bed_no):
        if self._conn is None:
            return
        self._conn.execute(
            "DELETE FROM ward_beds WHERE bed_no = ?", (bed_no,))
        self._conn.commit()

    # ------------------------------------------------------------ wards
    def _public_ward(self, ward):
        """A ward copy with its beds listed (bed numbers, sorted)
        and its bed count — callers cannot change the stored one."""
        beds = sorted(b for b, w in self.bed_ward.items()
                      if w == ward["id"])
        out = dict(ward)
        out["beds"] = beds
        out["bed_count"] = len(beds)
        return out

    def add_ward(self, name, notes="", created_by=None):
        """Add a ward. The name is required and must be unique
        (case-insensitive, ignoring a trailing ' Ward' — so 'Male'
        and 'Male Ward' count as the same name). A new ward starts
        with no beds; Admin adds beds to it afterwards. Returns the
        stored ward (with its beds list)."""
        name = str(name or "").strip()
        if not name:
            raise ValueError("Ward name is required.")
        for ward in self.wards.values():
            if _norm_name(ward["name"]) == _norm_name(name):
                raise ValueError(
                    f"A ward called '{ward['name']}' already exists.")
        ward = {
            "id": self.next_id,
            "name": name,
            "notes": str(notes or "").strip(),
            "created_by": created_by,
            "created_at": _now(),
        }
        with self._lock:
            self.wards[ward["id"]] = ward
            self.next_id += 1
            self._insert_ward(ward)
        return self.get_ward(ward["id"])

    def get_ward(self, ward_id):
        """One ward (a copy with its beds list), or None."""
        ward = self.wards.get(ward_id)
        return self._public_ward(ward) if ward is not None else None

    def list_wards(self):
        """All wards in id order, each with its beds list."""
        return [self._public_ward(w)
                for w in sorted(self.wards.values(),
                                key=lambda w: w["id"])]

    def update_ward(self, ward_id, **fields):
        """Edit a ward — only the given fields change, the ID never
        changes. A new name must still be unique. Unknown fields
        are ignored. Returns the updated ward."""
        with self._lock:
            ward = self.wards.get(ward_id)
            if ward is None:
                raise ValueError("Ward not found.")
            if "name" in fields:
                name = str(fields["name"] or "").strip()
                if not name:
                    raise ValueError("Ward name is required.")
                for other in self.wards.values():
                    if other["id"] != ward_id and \
                            _norm_name(other["name"]) == _norm_name(name):
                        raise ValueError(
                            f"A ward called '{other['name']}'"
                            " already exists.")
                ward["name"] = name
            if "notes" in fields:
                ward["notes"] = str(fields["notes"] or "").strip()
            self._update_ward(ward)
        return self.get_ward(ward_id)

    def delete_ward(self, ward_id):
        """Delete a ward — only when it has NO beds at all (the
        Hospital refuses first when beds are occupied or admissions
        are active, and Admin moves the beds out first). Returns
        the deleted ward, or None when there is no such ward."""
        with self._lock:
            ward = self.wards.get(ward_id)
            if ward is None:
                return None
            if any(w == ward_id for w in self.bed_ward.values()):
                raise ValueError(
                    f"Ward '{ward['name']}' still has beds — move"
                    " them to another ward (or remove them) first.")
            del self.wards[ward_id]
            self._delete_ward(ward_id)
        return dict(ward)

    # ------------------------------------------------------------ beds
    def bed_numbers(self, ward_id=None):
        """All bed numbers in the hospital (sorted), or only the
        beds of one ward."""
        if ward_id is None:
            return sorted(self.bed_ward)
        return sorted(b for b, w in self.bed_ward.items()
                      if w == ward_id)

    def total_beds(self):
        """How many beds the hospital has right now."""
        return len(self.bed_ward)

    def next_bed_no(self):
        """The next free bed number — the smallest positive number
        no bed uses right now (so a removed bed's number can be
        used again)."""
        taken = set(self.bed_ward)
        bed_no = 1
        while bed_no in taken:
            bed_no += 1
        return bed_no

    def ward_of_bed(self, bed_no):
        """The ward a bed belongs to (a copy with its beds list),
        or None when there is no such bed."""
        ward_id = self.bed_ward.get(bed_no)
        if ward_id is None:
            return None
        return self.get_ward(ward_id)

    def ward_id_of_bed(self, bed_no):
        """The ward id a bed belongs to, or None."""
        return self.bed_ward.get(bed_no)

    def add_bed(self, ward_id, bed_no=None):
        """Add a bed to a ward. ``bed_no`` is the next free number
        when not given; a given number must be free (not used by
        any bed). Returns the bed number."""
        with self._lock:
            if ward_id not in self.wards:
                raise ValueError("Ward not found.")
            if bed_no is None:
                bed_no = self.next_bed_no()
            if isinstance(bed_no, bool) or not isinstance(bed_no, int):
                raise ValueError("Bed number must be a whole number.")
            if bed_no < 1:
                raise ValueError("Bed number must be 1 or more.")
            if bed_no in self.bed_ward:
                raise ValueError(f"Bed {bed_no} already exists.")
            self.bed_ward[bed_no] = ward_id
            self._insert_bed(bed_no, ward_id)
        return bed_no

    def move_bed(self, bed_no, to_ward_id):
        """Move a bed to another ward. The bed and the target ward
        must both exist (the Hospital refuses first when the bed is
        occupied). Returns the bed's new ward."""
        with self._lock:
            if bed_no not in self.bed_ward:
                raise ValueError(f"Bed {bed_no} does not exist.")
            if to_ward_id not in self.wards:
                raise ValueError("Ward not found.")
            if self.bed_ward[bed_no] == to_ward_id:
                raise ValueError(
                    f"Bed {bed_no} is already in that ward.")
            self.bed_ward[bed_no] = to_ward_id
            self._update_bed(bed_no, to_ward_id)
        return self.get_ward(to_ward_id)

    def remove_bed(self, bed_no):
        """Remove a bed from its ward (the Hospital refuses first
        when the bed is occupied). Returns the removed bed number,
        or None when there is no such bed."""
        with self._lock:
            if bed_no not in self.bed_ward:
                return None
            del self.bed_ward[bed_no]
            self._delete_bed(bed_no)
        return bed_no

    # ------------------------------------------------------------ migration
    def canonical_ward_name(self, label):
        """The canonical ward name for an old free-text ward label
        ('General' -> 'General Ward', 'ICU' -> 'ICU'), or None
        when no ward matches the label."""
        needle = _norm_name(label)
        for ward in self.wards.values():
            if _norm_name(ward["name"]) == needle:
                return ward["name"]
        return None
