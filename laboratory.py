"""Laboratory management for the Hospital Management System.

Step 14 of the improvement plan: the lab test catalogue, lab test
orders for patients, sample collection, results with Normal / High /
Low flags, and cancellation.

A **lab test** is one entry in the catalogue: a name (e.g. "Blood
Sugar (Fasting)"), a category (Blood, Urine, Imaging or Other), a
price in rupees, and a normal range written as plain text (e.g.
"70-110 mg/dL"). The catalogue starts EMPTY on a fresh install (the
same zero-data rule as doctors) and Admin adds the tests. Deleting a
test that already has orders is refused — the orders are history.

A **lab order** is one test ordered for one patient: it is linked to
the patient, the ordering doctor and optionally one appointment (its
APT ID). The test's price is copied into the order when it is made,
so later catalogue edits never rewrite what a patient was charged.
An order moves ``Ordered -> Sample Collected -> Completed`` and can
be ``Cancelled`` from Ordered or Sample Collected (never from
Completed). Entering a result finishes the order: the result value,
unit and remarks are stored, and when both the value and the normal
range are numeric the result is auto-flagged ``Normal`` / ``High`` /
``Low``. A non-numeric result ("Negative", "Positive", "Clear") is
still saved — it just gets no flag.

Both live in ``lab_tests`` / ``lab_orders`` tables in the same
SQLite file (``hospital.db``) as everything else, so they survive a
restart — but like the bills and discharge tables, they are managed
only here; ``Database.save()`` never touches them. With no database
path the store is purely in-memory (used by the unit tests).
"""

import datetime
import os
import re
import sqlite3
import threading

LAB_CATEGORIES = ("Blood", "Urine", "Imaging", "Other")

LAB_ORDER_STATUSES = ("Ordered", "Sample Collected", "Completed",
                      "Cancelled")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_tests(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Other',
    price INTEGER NOT NULL DEFAULT 0,
    normal_range TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lab_orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    patient_name TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    doctor_name TEXT NOT NULL,
    apt_id TEXT,
    test_id INTEGER NOT NULL,
    test_name TEXT NOT NULL,
    category TEXT NOT NULL,
    price INTEGER NOT NULL,
    normal_range TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL,
    ordered_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Ordered',
    ordered_by TEXT,
    collected_by TEXT,
    collected_at TEXT,
    result_value TEXT,
    result_unit TEXT,
    result_remarks TEXT,
    result_by TEXT,
    result_at TEXT,
    flag TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT
);
"""


def _now():
    """Local timestamp, second precision — when it happened."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _today():
    return datetime.date.today().isoformat()


def _number(text):
    """A plain number from text, or None (so "Negative" stays text)."""
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def flag_for_result(value, normal_range):
    """Normal / High / Low for a numeric result against a numeric
    normal range — or None when either side is not numeric.

    The range is read from its numbers: "70-110 mg/dL" gives low 70,
    high 110; a single bound works too — "< 200" / "below 200" is a
    high bound only, "> 50" / "above 50" a low bound only. A range
    with no numbers at all ("Negative") never flags anything.
    """
    number = _number(value)
    if number is None:
        return None
    text = str(normal_range or "").strip()
    if not text:
        return None
    # "70–110" and "70—110" read the same as "70-110". The number
    # pattern must NOT swallow the range dash as a minus sign —
    # "70-110" has to give [70, 110], not [70, -110] — so a number
    # may not start right after a digit or a decimal point.
    text = text.replace("–", "-").replace("—", "-")
    found = re.findall(r"(?<![\d.])\d+(?:\.\d+)?", text)
    if len(found) >= 2:
        low, high = float(found[0]), float(found[1])
    elif len(found) == 1:
        only = float(found[0])
        lowered = text.lower()
        if any(word in lowered for word in
               ("<", "below", "under", "less than", "up to", "max")):
            low, high = None, only
        elif any(word in lowered for word in
                 (">", "above", "over", "more than", "min")):
            low, high = only, None
        else:
            return None
    else:
        return None
    if low is not None and number < low:
        return "Low"
    if high is not None and number > high:
        return "High"
    return "Normal"


def _clean_test_fields(name, category, price, normal_range, notes):
    """Catalogue fields, cleaned — or a ValueError with a plain
    message. Name is required; price is whole rupees, 0 or more;
    category must be one of the four known kinds."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("Test name is required.")
    category = str(category or "Other").strip()
    if category not in LAB_CATEGORIES:
        raise ValueError(
            "Category must be one of: " + ", ".join(LAB_CATEGORIES) + ".")
    if isinstance(price, bool):
        raise ValueError("Price must be a whole number of rupees.")
    if isinstance(price, float):
        # 10.5 must be refused, not silently truncated to 10.
        if not price.is_integer():
            raise ValueError("Price must be a whole number of rupees.")
        price = int(price)
    elif not isinstance(price, int):
        try:
            price = int(price)
        except (TypeError, ValueError):
            raise ValueError("Price must be a whole number of rupees.")
    if price < 0:
        raise ValueError("Price cannot be negative.")
    return {"name": name, "category": category, "price": price,
            "normal_range": str(normal_range or "").strip(),
            "notes": str(notes or "").strip()}


class LabStore:
    """Lab tests + lab orders in memory, saved to SQLite when a
    database path is given.

    One persistent connection (``check_same_thread=False``) guarded by
    a lock, like Billing, StatusHistory and DischargeStore — the
    threaded web server shares one store.
    """

    def __init__(self, db_path=None):
        self.path = os.path.abspath(db_path) if db_path else None
        self._lock = threading.Lock()
        self._conn = None
        self.tests = {}    # test id -> test dict
        self.orders = {}   # order id -> order dict
        self.next_test_id = 1
        self.next_order_id = 1
        if self.path is not None:
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            with self._lock:
                self._conn.executescript(_SCHEMA)
                self._conn.commit()
                # Step 14 fix: lab_orders created before the
                # cancelled_by / cancelled_at columns existed (the
                # first Step 14 build) gains them here, the same
                # PRAGMA + ALTER TABLE pattern database.py uses for
                # patients/appointments — old rows keep NULL (never
                # cancelled) and nothing is lost.
                cols = [row[1] for row in self._conn.execute(
                    "PRAGMA table_info(lab_orders)")]
                for column in ("cancelled_by", "cancelled_at"):
                    if column not in cols:
                        self._conn.execute(
                            "ALTER TABLE lab_orders ADD COLUMN"
                            f" {column} TEXT")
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
        self.tests, self.orders = {}, {}
        self.next_test_id = 1
        self.next_order_id = 1
        for (tid, name, category, price, normal_range,
             notes) in self._conn.execute(
                "SELECT id, name, category, price, normal_range, notes"
                " FROM lab_tests ORDER BY id"):
            self.tests[tid] = {
                "id": tid, "name": name, "category": category,
                "price": price, "normal_range": normal_range,
                "notes": notes,
            }
            self.next_test_id = max(self.next_test_id, tid + 1)
        for row in self._conn.execute(
                "SELECT id, patient_id, patient_name, doctor_id,"
                " doctor_name, apt_id, test_id, test_name, category,"
                " price, normal_range, date, ordered_at, status,"
                " ordered_by, collected_by, collected_at, result_value,"
                " result_unit, result_remarks, result_by, result_at,"
                " flag, cancelled_by, cancelled_at"
                " FROM lab_orders ORDER BY id"):
            (oid, pid, pname, doc_id, doc_name, apt_id, test_id,
             test_name, category, price, normal_range, date, ordered_at,
             status, ordered_by, collected_by, collected_at,
             result_value, result_unit, result_remarks, result_by,
             result_at, flag, cancelled_by, cancelled_at) = row
            self.orders[oid] = {
                "id": oid, "patient_id": pid, "patient_name": pname,
                "doctor_id": doc_id, "doctor_name": doc_name,
                "apt_id": apt_id, "test_id": test_id,
                "test_name": test_name, "category": category,
                "price": price, "normal_range": normal_range,
                "date": date, "ordered_at": ordered_at,
                "status": status, "ordered_by": ordered_by,
                "collected_by": collected_by,
                "collected_at": collected_at,
                "result_value": result_value,
                "result_unit": result_unit,
                "result_remarks": result_remarks,
                "result_by": result_by, "result_at": result_at,
                # A blank flag is "" (never None) — the API and the
                # frontend both read it as "no flag".
                "flag": flag or "",
                "cancelled_by": cancelled_by,
                "cancelled_at": cancelled_at,
            }
            self.next_order_id = max(self.next_order_id, oid + 1)

    # ------------------------------------------------------------ save
    def _insert_test(self, test):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO lab_tests(id, name, category, price,"
            " normal_range, notes) VALUES (?, ?, ?, ?, ?, ?)",
            (test["id"], test["name"], test["category"],
             test["price"], test["normal_range"], test["notes"]),
        )
        self._conn.commit()

    def _update_test(self, test):
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE lab_tests SET name = ?, category = ?, price = ?,"
            " normal_range = ?, notes = ? WHERE id = ?",
            (test["name"], test["category"], test["price"],
             test["normal_range"], test["notes"], test["id"]),
        )
        self._conn.commit()

    def _delete_test_row(self, test_id):
        if self._conn is None:
            return
        self._conn.execute("DELETE FROM lab_tests WHERE id = ?",
                           (test_id,))
        self._conn.commit()

    def _insert_order(self, order):
        if self._conn is None:
            return
        self._conn.execute(
            "INSERT INTO lab_orders(id, patient_id, patient_name,"
            " doctor_id, doctor_name, apt_id, test_id, test_name,"
            " category, price, normal_range, date, ordered_at, status,"
            " ordered_by, collected_by, collected_at, result_value,"
            " result_unit, result_remarks, result_by, result_at, flag,"
            " cancelled_by, cancelled_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (order["id"], order["patient_id"], order["patient_name"],
             order["doctor_id"], order["doctor_name"], order["apt_id"],
             order["test_id"], order["test_name"], order["category"],
             order["price"], order["normal_range"], order["date"],
             order["ordered_at"], order["status"], order["ordered_by"],
             order["collected_by"], order["collected_at"],
             order["result_value"], order["result_unit"],
             order["result_remarks"], order["result_by"],
             order["result_at"], order["flag"],
             order.get("cancelled_by"), order.get("cancelled_at")),
        )
        self._conn.commit()

    def _update_order(self, order):
        """Write back one order's status + result fields after a
        collect / result / cancel."""
        if self._conn is None:
            return
        self._conn.execute(
            "UPDATE lab_orders SET status = ?, collected_by = ?,"
            " collected_at = ?, result_value = ?, result_unit = ?,"
            " result_remarks = ?, result_by = ?, result_at = ?,"
            " flag = ?, cancelled_by = ?, cancelled_at = ?"
            " WHERE id = ?",
            (order["status"], order["collected_by"],
             order["collected_at"], order["result_value"],
             order["result_unit"], order["result_remarks"],
             order["result_by"], order["result_at"], order["flag"],
             order.get("cancelled_by"), order.get("cancelled_at"),
             order["id"]),
        )
        self._conn.commit()

    # ------------------------------------------------------------ catalogue
    def add_test(self, name, category="Other", price=0,
                 normal_range="", notes=""):
        """Add one test to the catalogue. Returns the stored test."""
        cleaned = _clean_test_fields(name, category, price,
                                     normal_range, notes)
        test = {"id": self.next_test_id, **cleaned}
        with self._lock:
            self.tests[test["id"]] = test
            self.next_test_id += 1
            self._insert_test(test)
        return dict(test)

    def edit_test(self, test_id, name=None, category=None, price=None,
                  normal_range=None, notes=None):
        """Change a catalogue test — only the fields you pass change.
        The price of orders already made never changes (they copied
        the price when they were ordered). Raises ValueError if the
        test does not exist or a new value is invalid. Returns the
        updated test."""
        with self._lock:
            test = self.tests.get(test_id)
            if test is None:
                raise ValueError("Lab test not found.")
            cleaned = _clean_test_fields(
                name if name is not None else test["name"],
                category if category is not None else test["category"],
                price if price is not None else test["price"],
                normal_range if normal_range is not None
                else test["normal_range"],
                notes if notes is not None else test["notes"])
            test.update(cleaned)
            self._update_test(test)
            return dict(test)

    def delete_test(self, test_id):
        """Remove a catalogue test — refused with a plain message when
        any order already references it (those orders are history).
        Returns True."""
        with self._lock:
            if test_id not in self.tests:
                raise ValueError("Lab test not found.")
            used = sum(1 for o in self.orders.values()
                       if o["test_id"] == test_id)
            if used:
                raise ValueError(
                    "This test cannot be deleted — it already has"
                    f" {used} order(s).")
            del self.tests[test_id]
            self._delete_test_row(test_id)
        return True

    def get_test(self, test_id):
        """One catalogue test (a copy), or None."""
        test = self.tests.get(test_id)
        return dict(test) if test is not None else None

    def list_tests(self, category=None):
        """All catalogue tests in id order, optionally one category."""
        out = []
        for test in sorted(self.tests.values(), key=lambda t: t["id"]):
            if category is not None and test["category"] != category:
                continue
            out.append(dict(test))
        return out

    # ------------------------------------------------------------ orders
    def order_tests(self, patient_id, patient_name, doctor_id,
                    doctor_name, test_ids, apt_id=None, ordered_by=None):
        """Order one or more tests for a patient — one order per test.

        ``test_ids`` is a list of catalogue test ids (at least one is
        required); every id must exist. Each order copies the test's
        name, category and price at order time, so later catalogue
        edits never rewrite what was charged. Returns the created
        orders (in the order the tests were given).
        """
        if not patient_name or not str(patient_name).strip():
            raise ValueError("Patient name is required.")
        if not doctor_name or not str(doctor_name).strip():
            raise ValueError("Doctor name is required.")
        if not test_ids or not isinstance(test_ids, list):
            raise ValueError("At least one lab test is required.")
        with self._lock:
            tests = []
            for tid in test_ids:
                test = self.tests.get(tid)
                if test is None:
                    raise ValueError(f"Lab test #{tid} not found.")
                tests.append(test)
            created = []
            for test in tests:
                order = {
                    "id": self.next_order_id,
                    "patient_id": patient_id,
                    "patient_name": patient_name,
                    "doctor_id": doctor_id,
                    "doctor_name": doctor_name,
                    "apt_id": (str(apt_id).strip() if apt_id else None),
                    "test_id": test["id"],
                    "test_name": test["name"],
                    "category": test["category"],
                    "price": test["price"],
                    "normal_range": test["normal_range"],
                    "date": _today(),
                    "ordered_at": _now(),
                    "status": "Ordered",
                    "ordered_by": ordered_by,
                    "collected_by": None,
                    "collected_at": None,
                    "result_value": None,
                    "result_unit": None,
                    "result_remarks": None,
                    "result_by": None,
                    "result_at": None,
                    # A blank flag is "" (never None).
                    "flag": "",
                    "cancelled_by": None,
                    "cancelled_at": None,
                }
                self.orders[order["id"]] = order
                self.next_order_id += 1
                self._insert_order(order)
                created.append(self.get_order(order["id"]))
        return created

    def get_order(self, order_id):
        """One lab order (a copy — callers cannot change the stored
        one), or None."""
        order = self.orders.get(order_id)
        return dict(order) if order is not None else None

    def list_orders(self, patient_id=None, doctor_id=None, status=None,
                    test_id=None):
        """All lab orders in id order, optionally filtered by
        patient, doctor, status or test."""
        out = []
        for order in sorted(self.orders.values(),
                            key=lambda o: o["id"]):
            if patient_id is not None \
                    and order["patient_id"] != patient_id:
                continue
            if doctor_id is not None \
                    and order["doctor_id"] != doctor_id:
                continue
            if status is not None and order["status"] != status:
                continue
            if test_id is not None and order["test_id"] != test_id:
                continue
            out.append(dict(order))
        return out

    def collect_order(self, order_id, collected_by=None):
        """Mark the sample collected (Ordered -> Sample Collected).
        Raises ValueError if the order does not exist or is not
        waiting for collection. Returns the updated order."""
        with self._lock:
            order = self.orders.get(order_id)
            if order is None:
                raise ValueError("Lab order not found.")
            if order["status"] != "Ordered":
                raise ValueError(
                    "Only an Ordered test can be collected — this one"
                    f" is {order['status']}.")
            order["status"] = "Sample Collected"
            order["collected_by"] = collected_by
            order["collected_at"] = _now()
            self._update_order(order)
        return self.get_order(order_id)

    def enter_result(self, order_id, value, unit="", remarks="",
                     result_by=None):
        """Enter a result (Sample Collected -> Completed).

        The value is kept as text, so "Negative" works as well as
        "98". When the value is numeric and the normal range frozen
        into the order at order time is numeric too, the result is
        flagged Normal / High / Low. Raises ValueError if
        the order does not exist, is not waiting for a result, or the
        value is empty. A Completed order cannot be edited again.
        Returns the updated order.
        """
        value = str(value or "").strip()
        if not value:
            raise ValueError("Result value is required.")
        with self._lock:
            order = self.orders.get(order_id)
            if order is None:
                raise ValueError("Lab order not found.")
            if order["status"] != "Sample Collected":
                raise ValueError(
                    "Only a collected sample can take a result — this"
                    f" one is {order['status']}.")
            test = self.tests.get(order["test_id"])
            normal_range = order.get("normal_range") or (
                test["normal_range"] if test else "")
            order["result_value"] = value
            order["result_unit"] = str(unit or "").strip()
            order["result_remarks"] = str(remarks or "").strip()
            order["result_by"] = result_by
            order["result_at"] = _now()
            # A blank flag is "" (never None).
            order["flag"] = flag_for_result(value, normal_range) or ""
            order["status"] = "Completed"
            self._update_order(order)
        return self.get_order(order_id)

    def cancel_order(self, order_id, cancelled_by=None):
        """Cancel an order (Ordered or Sample Collected -> Cancelled).
        A Completed order can never be cancelled, and a Cancelled
        order stays cancelled. Returns the updated order."""
        with self._lock:
            order = self.orders.get(order_id)
            if order is None:
                raise ValueError("Lab order not found.")
            if order["status"] == "Completed":
                raise ValueError(
                    "A completed test cannot be cancelled.")
            if order["status"] == "Cancelled":
                raise ValueError("This order is already cancelled.")
            order["status"] = "Cancelled"
            order["cancelled_by"] = cancelled_by
            order["cancelled_at"] = _now()
            self._update_order(order)
        return self.get_order(order_id)
