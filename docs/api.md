# REST API Reference

Base URL: `http://127.0.0.1:8000` (default). All responses are JSON with an
`ok` flag. Errors return `{"ok": false, "error": "..."}` with a 4xx status.

## Login first

**Every `/api/*` call needs a login.** Log in with `POST /api/login`
(sets an `hms_session` cookie, valid 12 hours), then send that cookie
with every later call. Without a valid session the API answers
**401 `{"ok": false, "error": "Please log in first."}`**; an action your
role is not allowed returns **403 `{"ok": false, "error": "Not allowed
for your role (X)."}`**. The dashboard serves `web/login.html` instead
of the dashboard when you are not logged in.

Default Admin account (first run): `admin` / `admin123` — change it
after login. Roles and permissions: Admin (everything), Doctor (view
patients + own appointments, add notes), Receptionist (register
patients, book appointments, beds, pharmacy). See the README's
[Login & Roles](../README.md#login--roles) table.

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| POST | `/api/login` | `{username, password}` | Log in. Sets the `hms_session` cookie (HttpOnly, 12h). Returns `{ok, message, user: {username, role, doctor_id}}` |
| POST | `/api/logout` | — | Log out (drops the session, clears the cookie) |
| GET | `/api/me` | — | The logged-in user `{username, role, doctor_id}` |
| GET | `/api/users` | — | Admin only. All users (username, role, linked doctor) — never passwords |
| POST | `/api/users` | `{username, password, role, doctor_id?}` | Admin only. Create a user. `role` is Admin / Doctor / Receptionist; `doctor_id` links a Doctor to one doctor's queue (empty = all queues) |
| POST | `/api/users/<username>/reset` | `{new_password}` | Admin only. Reset a user's password without knowing the old one |
| POST | `/api/change-password` | `{current_password, new_password, new_password_again}` | Any logged-in user. Change your own password |

A Doctor user linked to a doctor (e.g. `D1`) sees only that doctor in
`GET /api/doctors` and in the `doctors` list inside `GET /api/state`;
other roles see all doctors.

The server saves all data to `hospital.db` (SQLite, created automatically
next to `server.py`) on every change, so restarting the server keeps
everything — patients, notes, doctors, appointments, beds, pharmacy
queue and shifts. A fresh install starts with no doctors — staff add
their own with the Add Doctor form (CLI menu or web dashboard).

## State & Dashboard

| Method | Path | Description |
| ------ | ---- | ----------- |
| GET | `/api/state` | Everything the UI needs: patients (with notes), doctors (with queues), beds, pharmacy queue, shifts, on-duty doctor, last undo action, stats |
| GET | `/api/dashboard` | Step 7: the full dashboard payload — counts (patients, doctors, today's appointments, free beds, total revenue from Paid bills, pending bills), monthly appointment series (this year + rolling last 12 months), department split (appointments per doctor specialization), today's appointments with real statuses, recent-activity feed (status changes, registrations, bills, bookings), notification count (pending appointments + unpaid bills) and the pending items for the bell. Every number is live data from `hospital.db` — nothing is hardcoded. The old stats keys (patients, doctors, waiting, free_beds, billed_today, collected_today, unpaid_total) are still returned for compatibility |

## Patients (ops 1–4)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| POST | `/api/patients` | `{id, name, age, problem, father_name?, phone?, gender?, blood_group?, emergency_contact_name?, emergency_contact_phone?}` | Add patient. Fails if the ID already exists or fields are invalid. Step 8: Father Name, Phone and Gender are optional — a bad phone (letters in it) or gender (not Male / Female / Other) gets a 400. Step 20: Blood Group (A+ / A- / B+ / B- / AB+ / AB- / O+ / O-) and an emergency contact name + phone are optional the same way — a bad blood group gets a 400 |
| GET | `/api/patients?sort=id\|age` | — | Patients sorted with `bubble_sort` by id or age |
| GET | `/api/patients?name=ahm` | — | Step 5: patients whose name contains the query (partial, case-insensitive), sorted by id. No match returns an empty list, not an error. Step 8: the same search also matches an exact patient ID ("101") and a phone fragment ("0300" finds a phone 0300-...) |
| GET | `/api/patients/<id>` | — | Find one patient via `binary_search` on the id-sorted list; includes notes, discharge status + history, prescriptions, lab orders, OPD visits + IPD admissions, and (Step 17) the patient's `medical_records` + a `history_summary` (counts per kind). A Doctor asking for a patient who is not theirs gets an empty history summary here (the history endpoint itself refuses with 403) |
| POST | `/api/patients/<id>` | `{name?, age?, problem?, father_name?, phone?, gender?, blood_group?, emergency_contact_name?, emergency_contact_phone?}` | Step 5: edit a patient — only the given fields change, the ID never changes. Admin + Receptionist only. Bad values get a 400; missing patient gets a 404. Step 8: father_name, phone and gender can be changed the same way ("" clears one). Step 20: blood_group and the emergency contact name + phone work the same way |
| DELETE | `/api/patients/<id>` | — | Step 5: delete a patient — Admin only. Removes the record, notes and queued appointments and frees their bed; their bills are KEPT. Returns a summary of what was removed. Missing patient gets a 404 |
| POST | `/api/patients/<id>/notes` | `{note}` | Add a note (LinkedList) — also bumps the visit count |

## Doctors (op 5)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/doctors` | — | All doctors with fee, waiting count and their token queue (Emergency first) |
| POST | `/api/doctors` | `{id, name, spec, fee}` | Add a doctor (also joins the shift rotation) |

## Appointments (op 6)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| POST | `/api/appointments` | `{doctor_id, patient_id \| new_patient, type?, status?, reason?, notes?, date?, time?}` | Book a token. Step 8: `type` is General / Follow-up / Emergency — Emergency → `E-n`, the others → `N-n` (n = that doctor's queue count); when no `type` is given the old `emergency` flag still decides. PriorityQueue (binary heap) serves Emergency first. `date` is `YYYY-MM-DD` (empty = today), `time` is `HH:MM` 24-hour (empty = no fixed time); bad values get a 400 with a plain message. `status` is Pending (default) or Confirmed. `new_patient` (`{name, age, problem, father_name?, phone?, gender?, id?}`) registers a patient inline — the ID is auto-assigned when left out. Returns the full appointment including its unique Appointment ID (`APT-0001`, …) + token + fee + scheduled date/time. **Step 6:** a double booking — same doctor, same date, same time, while the existing appointment is still active — gets a 400 that says which token is in the way. New appointments start Pending |
| GET | `/api/appointments?date=YYYY-MM-DD&doctor_id=D1` | — | Appointments scheduled for that date (today by default), sorted by time then Emergency-first. `doctor_id` is optional; a Doctor user linked to one doctor only ever sees that doctor's appointments |
| GET | `/api/appointments/slots?doctor_id=D1&date=YYYY-MM-DD` | — | Step 8: that doctor's booked times for the day (time, token, status, patient name), sorted by time — the availability the booking form shows. Cancelled / No Show times are listed but do not block their slot. Bad date or unknown doctor gets a 400/404; a Doctor user linked to one doctor only ever sees their own day. Step 11: also returns the doctor's `availability` (working days/hours/breaks/duration, or `null` when not set), the generated `slots` (each `{time, available, token}` — working hours minus breaks in duration steps, booked ones marked with their token), and `unavailable_reason` (why the day has no slots: leave, holiday, non-working day — or `null`) |
| POST | `/api/appointments/<doctor>/<token>/status` | `{status}` | Step 6: change an appointment's status (one of the seven). Admin/Receptionist: any status, any queue. Doctor: only their own queue, only Checked In / In Progress / Completed — otherwise 403. Bad status or missing token gets a 400. Returns the updated appointment + its full history |
| GET | `/api/appointments/<doctor>/<token>/history` | — | Step 6: the recorded status changes for one appointment, oldest first — old status, new status, who changed it, when. A Doctor linked to one doctor may only read their own queue's. Missing doctor/token gets a 404 |
| GET | `/api/appointments/list?search=&date=&doctor_id=&department=&status=&sort=&order=&page=&per_page=` | — | Step 9: the appointments table, filtered/sorted/paged on the server. `search` matches patient name, APT ID or token (partial, case-insensitive); `sort` is date / time / patient_name / doctor_name / status (`order` asc or desc, default asc); `page` starts at 1, `per_page` is 1–100 (default 10). Returns `{appointments, total, pages, page, per_page}` — appointments booked before Step 8 have no APT ID (shown as "—"). A Doctor user linked to one doctor only ever sees that doctor's appointments. Bad `sort`/`page` values get a 400 |
| GET | `/api/appointments/by-id/<apt_id>` | — | Step 9: one appointment with everything — appointment (APT ID, token, date/time, type, reason, notes, fee, status, booking date), patient (incl. father_name / phone / gender), doctor, `payment` (`billed`, `bill_id`, `status` Paid/Unpaid, `total` — or "Not billed yet"), and the status `history`. Rows booked before Step 8 also work with `"D1:N-1"` (doctor + token) instead of an APT ID. Unknown APT ID gets a 404; a Doctor asking for another doctor's appointment gets a 403 |
| POST | `/api/appointments/by-id/<apt_id>/edit` | `{date?, time?, type?, reason?, notes?}` | Step 9: change date/time/type/reason/notes — only the keys sent change. Admin/Receptionist only (a Doctor gets a 403). A date/time change re-runs the Step 6 double-booking guard (a taken slot gets a 400 naming the token in the way); Step 11: it also re-runs the full availability check (working day, hours, break, leave, holiday, overlapping slot — a reschedule into a break or onto a leave day gets a 400 naming the reason, and editing only reason/notes/type skips the checks). A type change that flips the priority changes it in place and re-orders the queue — the token, APT ID, status and history stay put. Empty `date` keeps the current date; empty `time` clears the time (no fixed time). Unknown APT ID gets a 404, bad values a 400 |
| GET | `/api/appointments/export.csv?search=&date=&doctor_id=&department=&status=&sort=&order=` | — | Step 9: the currently filtered table as a CSV download (12 columns: APT ID, Patient, Patient ID, Doctor, Department, Date, Time, Type, Status, Token, Fee, Booked Date) — opens in Excel. Same filters as the list endpoint, no pagination. A Doctor linked to one doctor only exports their own queue |
| GET | `/api/appointments/export.pdf?search=&date=&doctor_id=&department=&status=&sort=&order=` | — | Step 9: the currently filtered table as a PDF download (pure-Python generator, `pdf_export.py` — no external library): landscape A4, title + date + the active filters, paginated with page numbers. Same filters as the list endpoint, no pagination |

Each queue item in `GET /api/doctors` and `/api/state` now also carries `booked_date` (when the token was issued), `appt_date` and `appt_time` (when the patient should come — `null` for appointments booked before Step 4), `status` (Step 6 — `Pending` for appointments booked before Step 6) and `apt_id`, `appt_type`, `reason`, `notes` (Step 8 — `null`/empty for appointments booked before Step 8).

## Availability, Leave & Holidays (op 23–24)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/availability?doctor_id=D1` | — | Step 11: that doctor's availability (`working_days`, `start_time`, `end_time`, `duration_minutes`, `breaks` — or `null` when not set) + their leave list. A Doctor user linked to one doctor is forced to their own doctor; other roles see any doctor. Unknown doctor gets a 404 |
| POST | `/api/availability` | `{doctor_id, working_days, start_time, end_time, duration_minutes, breaks}` | Step 11: set a doctor's working pattern. Admin only (403 otherwise). `working_days` is e.g. `["Mon","Tue","Wed","Thu","Fri"]`, `breaks` is e.g. `["13:00-14:00"]` (empty = none), `duration_minutes` is 5–120. Bad values get a 400 with a plain message |
| POST | `/api/availability/clear` | `{doctor_id}` | Step 11: remove a doctor's availability (back to "not set yet"). Admin only |
| POST | `/api/leaves` | `{doctor_id, start_date, end_date?, reason?}` | Step 11: add leave for a doctor (single date, or a range when `end_date` is given). Admin: any doctor. Doctor: only their own doctor (403 otherwise). Bad dates get a 400 |
| POST | `/api/leaves/<id>/delete` | — | Step 11: delete a leave. Admin: any. Doctor: only their own leaves. Unknown id gets a 404 |
| GET | `/api/holidays` | — | Step 11: all hospital holidays (`id`, `date`, `name`), sorted by date. Every role may view |
| POST | `/api/holidays` | `{date, name}` | Step 11: add a hospital holiday. Admin only. A date already listed gets a 400 |
| POST | `/api/holidays/<id>/delete` | — | Step 11: delete a holiday. Admin only. Unknown id gets a 404 |
| GET | `/api/notifications?type=&unread_only=&limit=` | — | Step 12: the logged-in user's notifications, newest first, with `unread_count` for the bell badge. `type` is one of booking, cancellation, reschedule, status, reminder, schedule (bad type gets a 400); `unread_only=1` lists unread only; `limit` defaults to 100. Calling it first generates tomorrow's reminders, so the list never misses one. A Doctor user linked to one doctor only ever sees their own queue's notifications plus hospital-wide ones. 401 without login |
| POST | `/api/notifications/<id>/read` | — | Step 12: mark one notification read. Returns the new `unread_count`. A notification the user cannot see gets a 404. 401 without login |
| POST | `/api/notifications/read-all` | — | Step 12: mark every visible notification read. Returns how many were marked and `unread_count: 0`. 401 without login |
| GET | `/api/reports/analytics?period=&date=&doctor_id=&department=` | — | Step 12: the analytics report — `period` daily / weekly / monthly (bad period gets a 400), `date` any day inside the period (defaults to today). Returns total, by-status counts for all 7 statuses, completed / cancelled / no-show counts + rates, per-doctor and per-department breakdowns, revenue (Paid bills in the period) + unpaid total, per-day counts, and the cancelled + no-show appointment lists. Step 14 adds a `lab` block (ordered / collected / completed / cancelled + lab revenue from Completed orders in the same period). A Doctor user linked to one doctor is forced to their own doctor, whatever they ask for. 401 without login |
| GET | `/api/reports/analytics.csv?...` | — | Step 12: the same report as a CSV download (same parameters and Doctor scoping as the JSON report). Opens in Excel |
| GET | `/api/reports/analytics.pdf?...` | — | Step 12: the same report as a PDF download (same parameters and Doctor scoping; pure-Python generator, no new dependency) |
| POST | `/api/patients/<id>/discharge` | `{reason?, notes?}` | Step 13: discharge a patient — frees their bed at once and records who/when/why. Admin discharges anyone; a Doctor only their own patients (403 otherwise); a Receptionist gets a 403. Unpaid bills come back as a warning (`unpaid_bills`, `unpaid_total`) and never block the discharge. Unknown patient gets a 404 |
| GET | `/api/patients/<id>/discharge` | — | Step 13: the discharge history for one patient, newest first, plus the discharge status (`discharged`, latest record, current bed, unpaid bills/total). Unknown patient gets a 404 |
| POST | `/api/patients/<id>/prescriptions` | `{doctor_id, apt_id?, items: [{medicine, dose, timing, duration, notes?}]}` | Step 13: write a prescription (at least one medicine, all four fields required per item). Admin any doctor; a Doctor only their own patients under their own doctor (403 otherwise); a Receptionist gets a 403. Unknown patient/doctor/appointment gets a 404/400 |
| GET | `/api/patients/<id>/prescriptions` | — | Step 13: one patient's prescriptions. A Doctor linked to one doctor only ever sees that doctor's. Unknown patient gets a 404 |
| GET | `/api/prescriptions/<id>` | — | Step 13: one prescription with its items, dispensed state (`dispensed_count`/`total_items`, `dispensed_by`/`dispensed_at`, `prescribed_by`) and appointment link. A Doctor linked to one doctor may only read their own doctor's (403 otherwise). Unknown id gets a 404 |
| POST | `/api/prescriptions/<id>/dispense` | `{positions?: [0-based item numbers]}` | Step 13: dispense at the pharmacy — Admin/Receptionist only (a Doctor gets a 403). No `positions` means every item not dispensed yet; a partial dispense leaves the prescription Active, a full one makes it Dispensed. A double dispense is refused with a 400. Unknown id gets a 404 |
| GET | `/api/lab/tests` | `?category=` | Step 14: the lab test catalogue (every role may read it; a Doctor linked to one doctor still sees the whole catalogue — it is not patient data). Unknown category just returns an empty list |
| POST | `/api/lab/tests` | `{name, category?, price?, normal_range?, notes?}` | Step 14: add a lab test to the catalogue — Admin only (403 otherwise). Empty name or a negative / non-whole price gets a 400 |
| POST | `/api/lab/tests/<id>` | `{name?, category?, price?, normal_range?, notes?}` | Step 14: edit a catalogue test — Admin only (403 otherwise). Only the fields you send change; orders already made keep the price and range they were ordered with. Unknown test gets a 404 |
| DELETE | `/api/lab/tests/<id>` | — | Step 14: delete a catalogue test — Admin only (403 otherwise). Refused with a 400 when any order references it. Unknown test gets a 404 |
| POST | `/api/patients/<id>/lab-orders` | `{test_ids: [1, 3], doctor_id, apt_id?}` | Step 14: order one or more lab tests for a patient (one order per test, price + normal range frozen at order time). Admin any patient; a Doctor only their own patients under their own doctor (403 otherwise); a Receptionist gets a 403. Unknown patient/test/doctor/appointment gets a 404/400 |
| GET | `/api/patients/<id>/lab-orders` | `?status=` | Step 14: one patient's lab orders, newest first. A Doctor linked to one doctor only ever sees that doctor's. Unknown patient gets a 404 |
| GET | `/api/lab-orders` | `?status=&q=&doctor_id=` | Step 14: all lab orders, newest first — `status` filters (Ordered / Sample Collected / Completed / Cancelled), `q` searches patient or test name, `doctor_id` filters by doctor. A Doctor linked to one doctor only ever sees that doctor's. Used by the Laboratory view |
| GET | `/api/lab-orders/<id>` | — | Step 14: one lab order with its result and flag. A Doctor linked to one doctor may only read their own doctor's (403 otherwise). Unknown id gets a 404 |
| POST | `/api/lab-orders/<id>/collect` | — | Step 14: collect the sample (Ordered → Sample Collected) — Admin/Receptionist only (a Doctor gets a 403). A Completed or Cancelled order is refused with a 400. Unknown id gets a 404 |
| POST | `/api/lab-orders/<id>/result` | `{value, unit?, remarks?}` | Step 14: enter a result (Sample Collected → Completed) — Admin or the ordering Doctor only (a Receptionist gets a 403; another doctor gets a 403). A numeric result is auto-flagged Normal / High / Low against the frozen range; a non-numeric value is still saved with a blank flag. A Completed or Cancelled order is refused with a 400. Unknown id gets a 404 |
| POST | `/api/lab-orders/<id>/cancel` | — | Step 14: cancel a lab order (Ordered or Sample Collected → Cancelled) — Admin or the ordering Doctor only (a Receptionist gets a 403; another doctor gets a 403). A Completed or already-Cancelled order is refused with a 400. Unknown id gets a 404 |
| GET | `/api/staff` | `?q=&role=&shift=&status=&department=` | Step 16: all staff, newest first — `q` searches name or notes, `role` filters (Nurse / Receptionist / Pharmacist / Lab Technician / Ward Boy / Accountant / Cleaner / Security / Other), `shift` filters (Morning / Evening / Night / Rotating), `status` filters (Active / On Leave / Left), `department` filters. A bad filter value gets a 400. Every role may read it. The response also carries a `summary` (total / active / on leave / left + per-role counts). Used by the Staff Management view |
| GET | `/api/staff/<id>` | — | Step 16: one staff member. Unknown id gets a 404 |
| POST | `/api/staff` | `{name, role, phone?, shift?, department?, joining_date?, salary?, notes?}` | Step 16: add a staff member — Admin only (403 otherwise). Empty name, a bad role / shift / date or a negative salary gets a 400. Joining date is YYYY-MM-DD (blank means today); salary is a whole number of rupees, 0 = not set |
| POST | `/api/staff/<id>` | `{name?, role?, phone?, shift?, department?, joining_date?, salary?, status?, notes?}` | Step 16: edit a staff member — Admin only (403 otherwise). Only the fields you send change; the ID never changes. A bad value gets a 400; unknown id gets a 404 |
| DELETE | `/api/staff/<id>` | — | Step 16: delete a staff member — Admin only (403 otherwise). Only that record goes away; patients, doctors, appointments and bills are never touched. Unknown id gets a 404 |
| GET | `/api/patients/<id>/history` | — | Step 17: one patient's complete history as a single timeline, newest first — appointments, OPD visits, IPD admissions, lab orders + results, prescriptions, discharges, bills, notes and clinical record entries, aggregated from the real data (nothing is duplicated). Each item carries date, time, kind, title, details, doctor and ref_id. The response also carries the patient and a `summary` (counts per kind + total). Viewing is every role; a Doctor only ever sees their OWN patients' history (403 otherwise). Unknown patient gets a 404 |
| GET | `/api/patients/<id>/medical-records` | — | Step 17: one patient's clinical record entries, newest first. A Doctor linked to one doctor only ever sees that doctor's entries. Unknown patient gets a 404 |
| POST | `/api/patients/<id>/medical-records` | `{doctor_id, record_type?, title, details, date?, apt_id?, opd_visit_id?}` | Step 17: add a clinical record entry — Admin + Doctor only (a Doctor only for their own patients, under their own doctor; a Receptionist gets a 403). Title and details are both required; type must be Consultation / Diagnosis / Lab Review / Prescription Note / Follow-up / Procedure / Other (blank means Consultation); date is YYYY-MM-DD (blank means today); the appointment / OPD visit link must belong to the same patient. Unknown patient/doctor/appointment/visit gets a 404; a bad value gets a 400 |
| POST | `/api/medical-records/<id>` | `{record_type?, title?, details?, date?, apt_id?, opd_visit_id?}` | Step 17: edit a clinical record entry — Admin + Doctor (a Doctor only their own doctor's entries; a Receptionist gets a 403). Only the fields you send change; the ID, patient and doctor never change. A bad value gets a 400; unknown id gets a 404; nothing to change gets a 400 |
| DELETE | `/api/medical-records/<id>` | — | Step 17: delete a clinical record entry — Admin only (403 otherwise). Only that entry goes away; the patient, appointments, lab orders, prescriptions and everything else are never touched. Unknown id gets a 404 |
| GET | `/api/wards` | — | Step 18: all wards with their beds (bed number, status Free / Occupied + patient name when occupied), bed count, occupied / free counts and occupancy %. Also carries `total_beds` for the whole hospital. Every role may read it |
| GET | `/api/wards/<id>` | — | Step 18: one ward with its beds. Unknown ward gets a 404 |
| POST | `/api/wards` | `{name, notes?}` | Step 18: add a ward — Admin only (403 otherwise). Empty name or a duplicate name (case-insensitive, ignoring a trailing " Ward") gets a 400. A new ward starts with no beds |
| POST | `/api/wards/<id>` | `{name?, notes?}` | Step 18: edit a ward — Admin only (403 otherwise). Only the fields you send change; the ID never changes. A duplicate name gets a 400; unknown ward gets a 404; nothing to change gets a 400 |
| DELETE | `/api/wards/<id>` | — | Step 18: delete a ward — Admin only (403 otherwise). Refused with a 400 while any bed in it is occupied (the message names the patient) or while it still has any beds at all — move the beds out first. Unknown ward gets a 404 |
| POST | `/api/wards/<id>/beds` | — | Step 18: add a bed to the ward — Admin only (403 otherwise). The new bed gets the next free bed number in the hospital (the smallest unused positive number, so a removed bed's number is reused). Unknown ward gets a 404 |
| POST | `/api/wards/<id>/beds/<bed_no>/move` | `{to_ward_id}` | Step 18: move a FREE bed to another ward — Admin only (403 otherwise). An occupied bed is refused with a 400 naming the patient in it. Unknown ward / bed / target ward gets a 404 |
| DELETE | `/api/wards/<id>/beds/<bed_no>` | — | Step 18: remove a FREE bed from the ward — Admin only (403 otherwise). An occupied bed is refused with a 400 naming the patient in it. Unknown ward / bed gets a 404 |
| POST | `/api/ipd/admissions` | `{patient_id, doctor_id, bed_no, ward_id?}` | Step 18: admitting now takes an optional `ward_id` — the bed must belong to that ward (400 otherwise, naming the ward the bed is in) and the admission's ward label becomes the ward's canonical name. The admit form picks a ward first, then only that ward's free beds. `GET /api/ipd/beds` now groups beds by ward with per-ward totals (total / occupied / free / occupancy %) |
| GET | `/api/display/queue` | — | Step 19: the waiting-room TV payload — PUBLIC, no login (a TV screen cannot log in), read-only, and the ONLY public endpoint. Per doctor (id, name, department) the now-serving token + the patient's FIRST name, and the next up to 5 waiting tokens (token + first name + status), plus `total_waiting`. No phone numbers, no full names, no ages, no fees, no bills — nothing private ever reaches the screen |
| POST | `/api/display/call-next` | `{doctor_id}` | Step 19: call the next token for a doctor — the first waiting appointment (Emergency first, then earliest time, then token order) moves to In Progress, recorded in the status history. Admin/Receptionist for any doctor, Doctor only for their own queue (403 otherwise). A 400 says plainly why nothing was called: already serving a token (complete it first), nobody waiting, or an unknown doctor |
| POST | `/api/display/call-again` | `{doctor_id}` | Step 19: re-announce the token being served — nothing changes, no status change, no history row. A 400 when nobody is being served right now. Admin/Receptionist for any doctor, Doctor only for their own queue (403 otherwise) |
| POST | `/api/display/complete` | `{apt_id}` or `{doctor_id, token}` | Step 19: complete the token being served (Completed — the same status change as elsewhere). Admin/Receptionist for any doctor, Doctor only for their own queue (403 otherwise). Unknown appointment gets a 404; nothing to identify it gets a 400 |
| GET | `/api/patients/<id>/qr-card` | — | Step 20: one patient's QR card — the card data (name, id, age, gender, blood group, emergency contact) + the QR payload URL (`{origin}/patient/<id>`, built from the request's own Host header so the URL matches how the server was reached) + the QR code as an SVG string. Same viewing rule as the patient record: Admin/Receptionist any patient, a Doctor only their own patients (403 otherwise); 401 without login, 404 unknown patient |
| GET | `/patient/<id>` | — | Step 20: a QR card scan lands here — redirects (302) to `/#patient-<id>` and the dashboard opens that patient's record after login (the hash is carried through the login page). Public: the redirect itself leaks nothing (just a patient ID) and the record still needs a login. A non-numeric id gets a 404 |

Step 11 booking rules (server-side, in `Hospital.book_appointment` and the
booking API — never client-only): a booking is refused with a 400 naming
the reason when the date is not one of the doctor's working days, the
time is outside working hours, the time falls inside a break, the doctor
is on leave that day, the day is a hospital holiday, or the slot overlaps
an active appointment (a 30-minute appointment at 09:00 blocks a 09:15
booking — the Step 6 guard is now duration-aware). A refused booking
never leaves a stray patient behind (the check runs before a new patient
is registered). A doctor with no availability set is only checked for
holiday/leave, and still books by free time entry; an untimed booking is
only checked for holiday/leave/working day.

## Beds (op 7)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/beds` | — | Every bed with status Free / Occupied + patient id (Step 18: beds now belong to wards — each bed also carries its `ward`) |
| POST | `/api/beds/assign` | `{bed, patient_id}` | Assign a free bed to a patient (Step 18: an unknown bed number is refused with a 400) |
| POST | `/api/beds/free` | `{bed}` | Free an occupied bed (Step 18: an unknown bed number is refused with a 400) |

## Undo (op 8)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| POST | `/api/undo` | — | Undo the last action from the undo stack (add patient / add note / book appointment / bed change). Returns what was undone |

## Pharmacy Queue (op 9)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/pharmacy` | — | Current pharmacy queue (FIFO) |
| POST | `/api/pharmacy` | `{token}` | Add a token / name to the queue |
| POST | `/api/pharmacy/serve` | — | Serve (dequeue) the next token |

## Shifts (op 10)

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/shifts` | — | Shift rotation list + who is on duty now |
| POST | `/api/shifts/rotate` | — | Rotate the circular queue — next doctor on duty |

## Billing (op 15)

Bills are created from a booked appointment — the first line item is
that appointment's consultation fee; extra charges (medicine, bed,
lab...) are added afterwards. Amounts are whole rupees; a bill's total
is always the sum of its line items. A token can be billed only once.
**Create / change needs Admin or Receptionist; reading is open to
every role (Doctor read-only).**

| Method | Path | Body | Description |
| ------ | ---- | ---- | ----------- |
| GET | `/api/bills` | — | All bills, newest last. Optional `?patient_id=<id>` and `?status=Paid\|Unpaid` filters |
| GET | `/api/bills/<id>` | — | One bill with its line items + total + status |
| POST | `/api/bills` | `{patient_id, doctor_id, token}` | Create a bill from a booked appointment. Fails if the token is unknown, belongs to another patient, or was already billed |
| POST | `/api/bills/<id>/charges` | `{label, amount}` | Add an extra charge (amount must be a whole number above 0) |
| POST | `/api/bills/<id>/pay` | — | Mark the bill Paid |
| POST | `/api/bills/<id>/unpay` | — | Mark the bill Unpaid again |
| GET | `/api/bills/export` | — | Download all bills as CSV (`bills.csv`) — `text/csv`, still needs a login |

## Reports (op 16)

| Method | Path | Description |
| ------ | ---- | ----------- |
| GET | `/api/reports` | Daily report for today: patients registered, appointments booked, billed / collected, per-doctor appointments, bed occupancy, unpaid bills |
| GET | `/api/reports?date=YYYY-MM-DD` | Same report for any date |

The dashboard (`GET /api/dashboard` and the stats inside
`GET /api/state`) also carries `billed_today`, `collected_today` and
`unpaid_total`.

## Notes

- `hospital.py` methods print instead of returning — except
  `create_bill()` and `daily_report()` (Step 3), which return their
  results so the server can use them. The server decides success from
  state before/after each call (e.g. `pid in patients_map`,
  notes count +1) and computes the booking token from the doctor's queue
  count after enqueue. `hospital.py` itself is not modified.
- There is no Exit operation in the web UI (op 12 in the CLI menu is
  intentionally left out).
