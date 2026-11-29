# Hospital Management System

A lightweight, zero-dependency hospital reception and OPD management system written in Python, paired with a browser-based dashboard.

It is built around classic data structures — a **singly linked list** for patient notes, a **stack** for undo, a **queue** for the pharmacy line, a **circular queue** for doctor shifts, and a **priority queue (binary heap)** for appointments — plus **bubble sort** and **binary search**, served over Python's standard-library `ThreadingHTTPServer`.

## Features

- **Patient Registration & Lookup**: Patients stored in a dict + list with input validation and duplicate-ID prevention; sorted view by ID or age (bubble sort); lookup by ID (binary search) or by name — type part of a name ("ahm" finds "Ahmed Khan") and matching is case-insensitive. A patient's name, age or problem can be edited (the ID never changes); deleting a patient (Admin only, with confirmation) removes their record, notes and queued appointments and frees their bed, while their bills are kept as financial records.
- **Patient Notes**: Visit notes kept in a linked list per patient; each note counts as a visit.
- **Doctor Directory**: Starts empty — add your own doctors with specialty and token fee. View doctors or add a new one.
- **Priority Appointments**: Book an appointment as Emergency or Normal — emergency tokens (`E-1`, `E-2`…) are always served before normal ones (`N-1`, `N-2`…). Every booking gets a unique Appointment ID (`APT-0001`, …) and a Type (General / Follow-up / Emergency), a Reason for Visit and Notes.
- **Appointment Date & Time**: Every appointment is scheduled for a date (`YYYY-MM-DD`, empty = today) and a time (`HH:MM`, 24-hour, empty = no fixed time). The **Schedule** view lists a day's appointments — for one doctor or all — sorted by time, then Emergency-first. The queue order itself never changes: date/time is for scheduling and display only.
- **Appointment Statuses**: Every appointment has a status — Pending, Confirmed, Checked In, In Progress, Completed, Cancelled or No Show. New appointments start Pending; every change is recorded with who made it and when, and the history survives a restart. Booking refuses a double booking: the same doctor cannot have two active appointments at the same date and time. Admin and Receptionist can set any status; a Doctor can only move their own queue's appointments to Checked In, In Progress or Completed.
- **Appointments Table & Details**: **All Appointments** lists every appointment with search (name / APT ID / token), filters (date, doctor, department, status), sortable columns and pagination (10 per page, server-side). Click **View** for the full details — patient, doctor, fee, payment status, booking date and the status-history timeline — with Edit, Reschedule (double-booking check re-run), Cancel and Print. Export the filtered table as **CSV** (Excel) or **PDF** (pure-Python generator, no new dependency).
- **Beds**: 10 beds — assign a patient to a free bed or free an occupied one.
- **Undo**: One-click undo for the last action (add patient, add note, book appointment, bed assign/free), powered by an undo stack.
- **Pharmacy Queue**: FIFO token queue — add a token, serve the next one, or view the line.
- **Shift Rotation**: Doctors rotate on duty through a circular queue.
- **Dashboard**: City Care Hospital dashboard — 6 live stat cards (patients, doctors, today's appointments, free beds, total revenue, pending bills), monthly appointments chart, today's appointments with statuses, department donut, recent activities, working search, notification bell, quick actions. Every number is real data from `hospital.db`.
- **Notifications**: In-app notifications, stored in `hospital.db` — a booking, a cancellation, a reschedule, a status change, a doctor's schedule change, and a reminder for tomorrow's appointments (each reminder created once, never duplicated). The dashboard bell shows the real unread count; clicking a notification opens its appointment's details page. The **Notifications** view filters by type (Booking / Cancellation / Reschedule / Status / Reminder / Schedule change) and All / Unread. A Doctor linked to one doctor only sees their own queue's notifications plus hospital-wide ones.
- **Reports & Analytics**: **Reports & Analytics** — Daily / Weekly / Monthly with a date picker and doctor + department filters: total appointments, by status (all 7), completion / cancellation / no-show rates, per-doctor and per-department breakdowns, revenue from Paid bills in the period + unpaid total, appointments-per-day bar chart and a department donut, plus cancelled and no-show lists. Export the current report as **CSV** (Excel) or **PDF**. A Doctor linked to one doctor only sees their own queue's figures.
- **SQLite Persistence**: All data is saved to `hospital.db` (created automatically) on every change — patients, notes, doctors, appointments, beds, pharmacy queue and shifts all survive a restart. The CLI and the web dashboard share the same database file. Delete `hospital.db` to start fresh.
- **Login & Roles**: Every user logs in with a username, password and role — Admin, Doctor or Receptionist — and can only do what their role allows (see [Login & Roles](#login--roles) below). Passwords are stored as salted hashes, never as plain text.
- **Billing**: Create a bill from a booked appointment — the consultation fee is the first line item — then add extra charges (medicine, bed charges, lab...). Mark bills Paid / Unpaid. A token is billed only once, and totals are always the sum of the line items.
- **Reports**: Daily report — patients registered today, appointments booked today, money billed and collected today, appointments per doctor, bed occupancy, unpaid bills. Export all bills as CSV.
- **Zero External Dependencies**: Runs on Python 3.9+ using only the standard library.

## Login & Roles

Both the CLI (`python hospital.py`) and the web dashboard ask you to log in first. On the very first run the system creates one default Admin account:

| Username | Password |
| -------- | -------- |
| `admin`  | `admin123` |

**Change this password after your first login** — in the CLI choose menu option **14. Change My Password**, or in the dashboard click your profile (top right) → **Change Password**. An Admin can also reset any user's password from **Settings → Manage Users**.

### Roles — what each role can do

| Action | Admin | Doctor | Receptionist |
| ------ | :---: | :----: | :----------: |
| View patients, doctors, dashboard | ✅ | ✅ | ✅ |
| Register patients | ✅ | ❌ | ✅ |
| Search patients by name | ✅ | ✅ | ✅ |
| Edit patient (name, age, problem) | ✅ | ❌ | ✅ |
| Delete patient (with confirmation) | ✅ | ❌ | ❌ |
| Add patient notes | ✅ | ✅ | ❌ |
| Book appointments | ✅ | ❌ | ✅ |
| Manage beds & pharmacy queue | ✅ | ❌ | ✅ |
| Rotate shifts | ✅ | ✅ | ✅ |
| Add doctors | ✅ | ❌ | ❌ |
| Undo last action | ✅ | ❌ | ❌ |
| Manage users (add user, reset password) | ✅ | ❌ | ❌ |
| Create bills & add charges | ✅ | ❌ | ✅ |
| Mark bills Paid / Unpaid | ✅ | ❌ | ✅ |
| View bills, reports & CSV export | ✅ | ✅ | ✅ |
| View notifications (own queue for a linked Doctor) | ✅ | ✅ | ✅ |
| Analytics reports (own queue for a linked Doctor) | ✅ | ✅ | ✅ |
| Discharge patients (Doctor: only their own patients) | ✅ | ✅* | ❌ |
| Write prescriptions (Doctor: only their own patients) | ✅ | ✅* | ❌ |
| Dispense prescriptions (pharmacy) | ✅ | ❌ | ✅ |
| View discharge history & prescriptions (Doctor: only their own doctor's) | ✅ | ✅ | ✅ |
| Change own password | ✅ | ✅ | ✅ |

A Doctor account can be **linked to one doctor** (e.g. `D1`) — then the dashboard and the CLI show only that doctor's appointment queue. A Doctor with no linked doctor sees all queues.

### Adding users (Admin only)

- **CLI:** log in as Admin → menu option **13. Users (Admin)** → *Add user* — enter a username, password, role, and (for a Doctor) the linked doctor ID.
- **Dashboard:** log in as Admin → **Settings → Manage Users** → fill in the *Add User* form.

Users are stored in the same `hospital.db` file, so they survive a restart. Sessions last 12 hours; closing the browser tab does not log you out, but restarting the server does (log in again).

## Billing & Reports

**How a bill is made:** book an appointment first (the token is
issued with the doctor's fee), then create the bill from that token —
the consultation fee becomes the first line item. Add extra charges
afterwards: medicine, bed charges, lab tests, anything (label +
amount in whole rupees). Mark the bill **Paid** when the patient pays.
A token can be billed only once, and the total is always the sum of
the line items — no tax, no discount, nothing hidden.

- **CLI:** log in → menu option **15. Billing** (create bill, add
  charge, view/list bills, mark paid/unpaid, export `bills.csv`) and
  **16. Reports** (1 = daily report for today or any date you type;
  2 = appointment analytics — Daily / Weekly / Monthly with doctor
  and department filters, plus CSV/PDF export to a file), and menu
  option **25. Notifications** (list unread, mark one read, mark all
  read).
- **Dashboard:** **Billing & Payments** in the sidebar (create-bill form, bills table, bill
  detail with items + add-charge + pay/unpay, Download CSV button)
  and **Reports & Analytics** in the sidebar (Daily / Weekly / Monthly
  selector, date picker, doctor + department filters, totals by
  status, completion / cancellation / no-show rates, per-doctor and
  per-department tables, appointments-per-day bar chart, department
  donut, cancelled and no-show lists, Export CSV / PDF buttons), and
  **Notifications** in the sidebar (filter by type and All / Unread,
  click one to open its appointment). The
  dashboard itself also shows **Billed Today** and **Collected Today**.

The daily report counts patients registered that day, appointments
booked that day, money billed and collected that day, appointments per
doctor, bed occupancy, and unpaid bills (count + total owed, all
time). Only Admin and Receptionist can create or change bills —
Doctors can view bills and reports (read-only).

## Appointment Date & Time

When you book an appointment you pick **when** the patient should
come: a date (`YYYY-MM-DD` — leave it empty for today) and a time
(`HH:MM` in 24-hour format, e.g. `10:30` — leave it empty for no fixed
time). A wrong date or time is rejected with a plain message and
nothing is booked. This scheduled date/time is different from the
booking date (the day the token was issued) — the daily report still
counts appointments by booking date, and the Emergency-first queue
order never changes.

- **CLI:** booking (menu option **6. Book Appt**) asks for date and
  time after the Emergency/Normal choice; menu option **17. Schedule**
  shows one day's appointments (today by default, or any date you
  type) for one doctor or all of them, sorted by time.
- **Dashboard:** the **Book Appointment** form has Date and Time
  fields (date defaults to today); the **Schedule** view (Appointments in the sidebar) has a date
  picker and a doctor filter and lists that day's appointments. Doctor
  queues also show each token's scheduled date/time.

Appointments booked before this feature have no scheduled date — they
still work everywhere (queue, billing, reports) but never appear in a
dated schedule view.

## Book Appointment Form

The booking form walks through three steps: **Patient, Doctor,
Appointment**.

1. **Patient** — search an existing patient by **ID, name or phone**
   ("0300" finds a patient whose phone is 0300-1234567) and pick them
   from the results; or register a **new patient without leaving the
   form** (name, age, problem, plus optional Father Name, Phone and
   Gender — the patient ID is assigned automatically).
2. **Doctor** — pick a **Department** (a doctor's specialization),
   then a **Doctor** in that department; the form shows the
   specialization and consultation fee, and the doctor's **already
   booked times for the chosen day**, so a taken slot is visible
   before you pick a time. (There are no fixed working hours yet —
   that comes in a later step — so any free time can be picked.)
3. **Appointment** — date, time, **Type** (General / Follow-up /
   Emergency — Emergency books an E- token, the others an N- token),
   **Reason for Visit**, **Additional Notes** and **Status** (Pending
   or Confirmed). A **Confirm & Book** button saves it and shows a
   confirmation summary — Appointment ID, token, patient, doctor,
   department, date/time, type, fee and status — with a **Generate
   Bill** button (the bill itself is only made when you ask for it).

Every booking gets a unique **Appointment ID** (`APT-0001`,
`APT-0002`, …) that keeps counting up and never repeats, even after a
restart. Patients also carry **Father Name, Phone and Gender** now
(added to the Add Patient and Edit Patient forms too; patients
registered before this feature simply show those fields as empty).

- **CLI:** menu option **6. Book Appt** runs the same flow — search
  or register a patient, pick department then doctor, see the booked
  times for the day, then date/time/type/reason/notes/status; it shows
  a confirmation summary and offers to generate the bill.
- **Dashboard:** the **Book Appointment** form (Appointments in the
  sidebar, or the Quick Action on the dashboard) is the same three
  steps, with live patient search and live booked-times.

## Appointments Table & Details Page

**All Appointments** (Appointments in the sidebar, or **View All** on
the dashboard's Today's Appointments table) lists every appointment
in one table: Appointment ID, Patient Name, Doctor Name, Department,
Date, Time, Type, Status and Actions (View / Edit / Cancel).

- **Search** matches patient name, Appointment ID or token ("bilal",
  "APT-0002", "E-1").
- **Filters** — date, doctor, department (specialization) and status;
  **sortable columns** (date, time, patient name, doctor name,
  status — click a column header); **pagination**, 10 per page, with
  page controls and the total count. Filtering, sorting and
  pagination happen on the server, so the browser only ever loads one
  page.
- **Export** downloads the *currently filtered* table as a **CSV**
  (opens in Excel) or a **PDF** (title, date and the active filters
  noted at the top, paginated, with page numbers).
- **Details page** — click **View** on any row: patient details
  (including Father Name, Phone, Gender), doctor details, department,
  date/time, type, reason, notes, fee, **payment status** (Paid /
  Unpaid / Not billed yet), booking date and status, plus the full
  **status-history timeline** (who changed what, when). From there
  you can **Edit** (date/time/type/reason/notes), **Reschedule**
  (a date/time change re-runs the double-booking check and refuses a
  taken slot, exactly like booking), **Cancel** (with confirmation)
  and **Print** (a print-friendly layout of the details page).
  After any change the table refreshes to show it.
- A type change that flips the priority (General ↔ Emergency)
  changes the priority in place and re-orders the queue — the token,
  the Appointment ID, the status and the status history all stay put,
  so the bill and the history stay linked to the appointment.
- **Roles:** Admin and Receptionist can view, edit, reschedule and
  cancel; a Doctor sees only their own queue and cannot edit
  appointment details (they still update the consultation statuses —
  Checked In / In Progress / Completed — from the status control).

- **CLI:** menu option **21. All Appointments** lists appointments
  with the same filters (search, date, doctor, department, status,
  sort, paged 10 at a time); pick one by Appointment ID for the full
  details, then edit/reschedule or cancel (Admin/Receptionist only;
  a Doctor sees only their own queue).

## Patient Search, Edit & Delete

**Search by ID, name or phone:** type all or part of a name — "ahm"
finds "Ahmed Khan" and "Ali Ahmed", and "AHMED" finds them too
(matching ignores case). A patient ID ("101") finds that patient, and
a phone fragment ("0300") finds patients whose phone contains those
digits. Nothing matching gives a plain "no patient found" message, not
an error. Every role can search.

**Edit:** change a patient's name, age and/or problem — the ID never
changes, and fields you leave alone stay as they are. Father Name,
Phone and Gender can be changed the same way (leave one blank in the
edit form to clear it). A renamed
patient's queued appointments show the new name too; bills keep the
name they were made with. Admin and Receptionist can edit; Doctors are
read-only here.

**Delete (Admin only):** deleting a patient removes their record, their
notes and their queued appointments (their tokens leave every doctor's
queue) and frees any bed they occupy. Their **bills are kept** — they
are financial records and keep the patient name they were made with.
Deletion always asks first: the CLI shows exactly what will go away
and only deletes when you type `YES`; the dashboard asks with a
confirmation dialog.

- **CLI:** menu option **3. Find Patient** now asks *By ID* or *By
  Name*; menu option **18. Edit Patient** (leave a field blank to keep
  it) and **19. Delete Patient** (Admin only, type `YES` to confirm).
- **Dashboard:** the **Find Patient** view (Patient Management in the sidebar) has a *Search by Name* form
  (results as a list of patient cards), and every patient card has
  **Edit** (Admin/Receptionist) and **Delete** (Admin only) buttons.

## Appointment Statuses

Every appointment has a status — **Pending, Confirmed, Checked In, In
Progress, Completed, Cancelled** or **No Show**. A new appointment
starts **Pending**; appointments booked before this feature was added
also show as Pending. Every status change is recorded — the old status,
the new status, who changed it and when — and the history is kept even
if the patient or the appointment is later deleted. The queue order
never changes when a status changes: Emergency is still served first.

**Who can change what:** Admin and Receptionist can set any status on
any doctor's queue. A Doctor can only change appointments in their own
queue, and only to **Checked In**, **In Progress** or **Completed** —
they cannot cancel or confirm an appointment.

**No double booking:** booking refuses a new appointment when the same
doctor already has an active appointment at the same date and time, and
says plainly which token is in the way. A Cancelled or No Show
appointment no longer blocks its slot, so a new booking can take it.
Appointments with no fixed time never collide with anything.

- **CLI:** menu option **20. Appointment Status** — type the doctor ID
  and token, see the current status and the full history, then pick the
  new status (1–7). Doctor queues and the Schedule view (menu 17) also
  show each appointment's status.
- **Dashboard:** every doctor card shows each token's status as a
  coloured badge, with a dropdown to change it and a **History** button
  that shows every recorded change. The Schedule table has a Status
  column too. Doctors only get the three statuses they are allowed to
  set in the dropdown.

## Doctor Availability & Scheduling

Each doctor can have their own working pattern: working days
(Mon–Sun), daily working hours (e.g. 09:00–17:00), breaks (e.g. lunch
13:00–14:00) and a consultation duration in minutes (15/20/30). From
that pattern the system generates the bookable slots for any date —
working hours minus breaks, in duration steps. The booking form shows
only the free slots for the chosen doctor and day (booked ones greyed
out); a doctor with no availability set yet shows a plain
"availability not set yet" note and still books by free time entry,
exactly as before.

**Booking is refused, with a plain reason, when:** the date is not
one of the doctor's working days, the time is outside working hours,
the time falls inside a break, the doctor is on leave that day, the
day is a hospital holiday, or the slot overlaps an active appointment
(a 30-minute appointment at 09:00 blocks a 09:15 booking too).
Rescheduling re-runs all of these checks. Leave (per doctor, single
date or range + optional reason) and hospital-wide holidays (date +
name) are managed from the dashboard and the CLI; on a leave or
holiday day the doctor has no slots and bookings are refused.

**Who can do what:** Admin manages availability, leave and holidays.
A Doctor views their own availability and adds/removes their OWN
leave only. A Receptionist views availability and slots only.

- **CLI:** menu **23. Availability** (pick a doctor, see their
  pattern and slots for a date; Admin sets or clears it) and menu
  **24. Leave & Holidays** (doctor leave + hospital holidays).
- **Dashboard:** Doctor Management → per-doctor **Availability**
  (set working days/hours/breaks/duration, view slots for a date,
  add/remove leave) and Appointments → **Holidays** (list/add/delete).
  The booking form's slot chips come live from the same slots API.

## Discharge & Prescriptions

A patient can be **discharged** — their bed frees up at once and the
discharge is recorded (who, when, from which bed, why). A patient who
occupies no bed can still be discharged from care the same way, with
no bed to free. The patient keeps their record, notes, appointments,
bills and prescriptions; only the bed is freed and nothing else is
removed — active queue entries stay exactly as they are. Discharge
records are an audit trail: they are only ever added, never edited or
deleted, even if the patient is deleted later.

**Unpaid bills never block a discharge** — they are shown as a
warning instead ("Rs 2500 still owed, 1 unpaid bill"), so the staff
can see the money and collect it, but the discharge always goes
through.

A doctor **writes a prescription** — medicines as line items
(medicine name, dose, timing/frequency, duration in days, optional
notes), linked to the patient, the prescribing doctor and optionally
one appointment (its APT ID). The pharmacy **dispenses** it: whole,
or item by item — a partly dispensed prescription stays **Active**
with the dispensed items marked, and becomes **Dispensed** (with who
and when) once every item is handed out. Dispensing an item twice is
refused, and "dispense all" on a partly dispensed prescription
finishes the remaining items instead of tripping over the ones already
given. Every prescription has a clean **print view** — hospital name,
patient, doctor, date, medicine table and a signature line — that
prints on its own (sidebar and buttons stay off the paper).

**Who can do what:** Admin discharges anyone and prescribes for
anyone, and dispenses. A Doctor only discharges and prescribes their
OWN patients (patients with an appointment under their linked doctor,
under that same doctor) and never dispenses. A Receptionist cannot
discharge or prescribe, but CAN dispense at the pharmacy. Viewing
discharge history and prescriptions is every role — a Doctor linked
to one doctor only ever sees that doctor's prescriptions.

- **CLI:** menu **26. Discharge Patient** (confirmation shows the bed
  to be freed and the unpaid-bills warning) and menu **27.
  Prescriptions** (view a patient's prescriptions, write a new one,
  dispense at the pharmacy, print one).
- **Dashboard:** Find Patient → the patient card shows a **Discharged**
  badge when the patient is currently discharged, the latest discharge
  (who/when/bed/reason), a **Discharge** button (with the unpaid-bills
  warning in the confirmation) and a **Prescriptions** section (list
  with per-item dispensed state, write form with + Add Medicine,
  Dispense and View / Print buttons). The patient list (View Sorted)
  has a Status column with the same Discharged marker.

## Laboratory Management

Admin keeps a **lab test catalogue** — test name, category (Blood /
Urine / Imaging / Other), price in rupees, normal range text (e.g.
"70–110 mg/dL") and optional notes. It starts **empty** on a fresh
install, like the doctor list: Admin adds the tests. A test can be
edited at any time, and deleted only when no order references it
(the delete is refused with a plain message otherwise).

Admin and a Doctor can **order** one or more tests for a patient —
linked to the patient, the ordering doctor and optionally one
appointment (its APT ID). A Doctor orders only for their OWN patients
(patients with an appointment under their linked doctor, under that
same doctor); a Receptionist cannot order. Each order freezes the
test's price and normal range at order time, so later catalogue edits
never rewrite history. An order moves **Ordered → Sample Collected →
Completed** (Admin or Receptionist collects the sample; Admin or the
ordering Doctor enters the result), or **Cancelled** from Ordered or
Sample Collected (Admin or the ordering Doctor). A Completed order can
never be edited again, and a Cancelled order takes no results.

**Entering a result:** value + unit + remarks. When the value is
numeric and the test has a numeric normal range ("low–high"), the
result is auto-flagged **Normal / High / Low**; when the value or the
range is not numeric (e.g. "Negative"), the result is still saved and
the flag stays blank.

- **CLI:** menu **28. Laboratory** (manage the catalogue, order tests,
  collect a sample, enter a result, cancel an order, view a patient's
  lab history).
- **Dashboard:** the sidebar **Laboratory Management** view (the
  "Soon" badge is gone) — the catalogue with add / edit / delete, an
  order form, and all lab orders with search (patient or test name)
  and filters (status, doctor). Find Patient → the patient card has
  a **Lab Tests** section (orders with status, results and flags, who
  ordered, when) and an order form. **Reports & Analytics** shows lab
  counts (ordered / collected / completed / cancelled) and lab revenue
  from Completed orders, in the same period as the rest of the report
  — the CSV and PDF exports carry the same lab block.

## Staff Management

Doctors are managed separately under Doctor Management — **Staff**
is the non-doctor hospital staff: Nurse, Receptionist, Pharmacist,
Lab Technician, Ward Boy, Accountant, Cleaner, Security, or Other.
Each record has a name, role, phone, shift (Morning / Evening /
Night / Rotating), department / ward label (OPD, Emergency, ICU,
General Ward, Pharmacy, Lab, or any other), joining date, monthly
salary in rupees (0 = not set), status (Active / On Leave / Left)
and notes. A member who Left keeps their record for history but no
longer counts as active staff.

- **CLI:** menu **30. Staff Management** (add staff, list / search /
  filter staff, edit staff, change status, delete staff with a YES
  confirmation, staff summary).
- **Dashboard:** the sidebar **Staff Management** view (the "Soon"
  badge is gone — since Step 17 no sidebar item carries "Soon" at
  all) — the staff list with search (name or notes) and filters
  (role, shift, status, department), an add form, and Edit / Status
  / Delete buttons, plus a summary (total, active, on leave, left,
  per-role counts). Adding, editing and deleting is Admin only;
  Doctors and Receptionists only view. Deleting a staff member
  removes only that record — patients, doctors, appointments and
  bills are never touched. **Reports & Analytics** shows the staff
  figures (total / active / on leave / left + per-role counts) —
  the CSV and PDF exports carry the same staff block.

## Medical Records

One patient's complete history in one place — every appointment,
OPD visit, IPD admission, lab order + result, prescription,
discharge, bill and note, in one chronological timeline, newest
first — plus the doctor's own clinical record entries (diagnosis,
symptoms, treatment plan) added per patient. The timeline is
built by aggregating the real data, never duplicated, so it can
never drift from the records themselves. A clinical entry has a
date (blank means today), a type (Consultation / Diagnosis / Lab
Review / Prescription Note / Follow-up / Procedure / Other), a
title and the details, optionally linked to one appointment (APT
ID) or one OPD visit.

- **CLI:** menu **31. Medical Records** (show a patient's full
  history, add / edit / delete a clinical record entry — deleting
  needs a YES confirmation).
- **Dashboard:** the sidebar **Medical Records** view — the LAST
  "Soon" module, so no sidebar item carries "Soon" any more. Pick
  a patient by ID or by name (or arrive from a patient card's
  Medical Record button), then the full timeline with kind labels,
  an Add Entry form, and Edit / Delete buttons on the clinical
  entries, plus a Print button that prints the patient's record
  cleanly. Viewing a history is every role (a Doctor only ever
  sees their own patients' history); adding and editing entries is
  Admin / Doctor (a Doctor only for their own patients, under
  their own doctor); deleting an entry is Admin only — a
  Receptionist never adds, edits or deletes clinical records.
  Deleting an entry removes only that entry; the patient,
  appointments, lab orders, prescriptions and everything else are
  never touched. The patient detail also carries a compact history
  summary (counts per kind).

## Ward System

Real wards with their own beds — no more 10 flat beds with a ward
label typed by hand. A fresh install starts with five wards that
together keep the old 10 beds: General Ward (beds 1–4), Male Ward
(5–6), Female Ward (7–8), Children Ward (9) and ICU (10). A
ward's capacity is simply the count of its beds — adding or
removing a bed changes it, and there is no separate capacity
number that could disagree. An Admin can add a ward, edit its
name/notes, add a bed to it (the new bed gets the next free
number in the hospital), move a FREE bed to another ward, or
remove a FREE bed. An occupied bed can never be moved or removed
— the refusal names the patient in it. A ward can only be
deleted when it has no beds at all (and no patients in it) — a
ward with beds but no patients cannot be deleted either; the
Admin must move its beds out first.

- **CLI:** menu **32. Wards** (list wards with occupancy, view a
  ward's beds, add / edit / delete a ward, add / move / remove a
  bed — Admin only). Admitting a patient (menu 29) is now
  ward-first: pick a ward, then only that ward's free beds are
  shown; the admission records the bed's ward.
- **Dashboard:** the sidebar **Wards** view — per-ward cards with
  beds total / occupied / free and occupancy %, ward detail with
  its beds (Free/Occupied + patient name), Add Ward form and
  Edit / Delete / move-bed / add-bed / remove-bed controls (Admin
  only; Doctor and Receptionist view only). The OPD/IPD
  bed-occupancy table groups beds by ward, and the Reports carry a
  per-ward occupancy breakdown. Databases made before this step
  are migrated on first load: the old beds 1–10 are assigned to
  the default wards and existing admissions keep working.

## OPD Display Screen

The waiting-room TV screen. It shows, per doctor, which token is
being served now (big, green) and which tokens are next — and the
receptionist calls the next token from the counter. Call Next takes
the first waiting appointment for a doctor — Emergency tokens
first, then earliest time, then token order — and moves it to In
Progress (recorded in the status history like every other status
change). If the doctor is already serving a token, Call Next
refuses and names it — complete it first. Call Again re-announces
the token being served without changing anything. Completing the
token frees the doctor for the next call.

- **TV screen:** open `display.html` in any browser pointed at the
  running server (e.g. `http://localhost:8000/display.html`) — no
  login needed, it is a public page that refreshes itself every 5
  seconds. Big high-contrast dark screen with the hospital name on
  top, one panel per doctor (Now Serving token huge + first name,
  Next tokens below), and a friendly "No patients waiting" state
  when the queue is empty. A sound toggle (OFF by default) makes
  the browser's own voice announce a new token in Roman Urdu
  words ("Token E-3, Dr. Tariq ke paas jayen") — no audio files.
  The screen only ever receives token + patient FIRST name — no
  phone numbers, no full names, no ages, no fees, no bills — so
  the public endpoint behind it is safe without a login.
- **CLI:** menu **33. OPD Display** (live queue per doctor, Call
  Next, Call Again, complete the token being served — Admin and
  Receptionist for any doctor, a Doctor only for their own queue).
- **Dashboard:** the sidebar **OPD Display** control view — the
  same live queue with Call Next / Call Again / Complete buttons
  (a Doctor only gets buttons for their own queue) plus an "Open
  TV Screen" button, refreshing itself every 5 seconds while open.

## QR Patient Card

Every patient gets a printable card — hospital name, patient
name + ID, age/gender, blood group, emergency contact, and a QR
code. Scanning the QR code opens that patient's record in the
system (after login). The QR payload carries NO medical data —
only the patient ID and the server address, e.g.
`http://127.0.0.1:8000/patient/101`.

- **QR code:** a real QR Code encoder (`qr_code.py`, pure Python
  standard library — byte mode, error-correction level M,
  versions 1–10, Reed-Solomon error correction, proper mask
  selection). No external QR library, no CDN, works offline.
  The tests include a decoder that proves the encoded data
  reads back to the exact payload.
- **Patient fields:** Blood Group (A+, A-, B+, B-, AB+, AB-, O+,
  O-, or blank), Emergency Contact Name and Emergency Contact
  Phone — all optional, on registration and edit (CLI and
  dashboard). Old patients load with blanks, shown as "—" on
  the card. A bad blood group is refused with a plain message.
- **Print:** the patient card has a **Print QR Card** button
  opening a clean print view (`patient-card.html?id=<id>`) —
  hospital name, patient name + ID, age/gender, blood group,
  emergency contact, big QR code, patient ID printed under the
  QR, and a Print button.
- **Scan:** scanning a card goes to `/patient/<id>`, which
  redirects to the dashboard and opens that patient's record
  after login (a Doctor only sees their own patients; an
  unknown patient gets a plain message). The **Find Patient**
  view also has a **Scan / Enter code** box — scan the QR, paste
  its link, or type the patient ID, and the patient opens (a
  barcode scanner types the code followed by Enter, which the
  box handles).
- **CLI:** menu **34. QR Patient Card** — pick a patient, see
  their card details + QR payload, and write a printable card
  HTML file (`patient-card-<id>.html`) into the current
  directory to open in a browser and print (QR embedded as
  inline SVG, no external files).
- **API:** `GET /api/patients/<id>/qr-card` returns the card
  data + payload + QR SVG (Admin/Receptionist any patient, a
  Doctor only their own patients; 401 without login, 403
  disallowed, 404 unknown patient).

## Quick Start

1. Clone the repository:

```bash
git clone https://github.com/WaleedAfzaal/smart-hospital-management-system.git
cd smart-hospital-management-system
```

2. Start the server:

```bash
python server.py
```

By default, the server binds to `http://127.0.0.1:8000` and opens the dashboard in your default browser.

### CLI Options

```bash
python server.py --host 127.0.0.1 --port 8080 --no-browser
```

- `--host`: Bind address (default: `127.0.0.1`)
- `--port`: Port number (default: `8000`)
- `--no-browser`: Start the server without opening a browser tab

You can also run the console version directly:

```bash
python hospital.py
```

## Project Structure

```text
.
├── hospital.py               # Hospital class — all data structures & operations
├── auth.py                   # Login & roles — password hashing, users table, permissions
├── billing.py                # Billing & reports data — bills table, totals, CSV export
├── database.py               # SQLite persistence — save/load whole state to hospital.db
├── discharge.py              # Discharge + prescriptions — discharges, prescriptions & items tables
├── pdf_export.py             # Pure-Python PDF generator (stdlib only) for the appointments table
├── qr_code.py                # Pure-Python QR Code encoder (stdlib only) for the patient card
├── status_history.py         # Append-only appointment status history table
├── hospital.db               # Local database file (auto-created, gitignored, never committed)
├── server.py                 # ThreadingHTTPServer, static file serving, and JSON REST API
├── web/
│   ├── index.html           # Single-page dashboard (all operations on one page)
│   ├── login.html           # Login page (shown when not logged in)
│   ├── display.html         # OPD waiting-room TV screen (public, no login)
│   ├── patient-card.html    # Printable QR Patient Card (login needed)
│   ├── styles.css           # Dashboard styling (light + dark mode)
│   └── app.js               # Frontend state, API calls, and DOM updates
├── docs/
│   ├── architecture.md      # Data structures, concurrency model, and state lifecycle
│   └── api.md               # REST API reference and payload examples
├── tests/
│   ├── test_hospital.py     # Unit tests for the Hospital class
│   ├── test_server.py       # End-to-end API tests for the web server
│   ├── test_auth.py         # Login, password hashing, and role permission tests
│   ├── test_billing.py      # Billing, reports, CSV export, and persistence tests
│   ├── test_appointments.py # Appointment date/time, schedule views, migration tests
│   ├── test_appointment_status.py # Appointment statuses, history, double-booking guard
│   ├── test_dashboard.py    # Step 7 dashboard data + API tests
│   ├── test_book_appointment.py # Step 8 booking form, APT IDs, slots endpoint
│   ├── test_appointments_table.py # Step 9 table, details, edit, CSV/PDF export
│   ├── test_patients.py     # Patient search by name, edit, delete, delete rule
│   └── test_database.py     # Persistence round-trip tests (save → restart → reload)
├── CONTRIBUTING.md
└── LICENSE
```

`hospital_system.py` is an earlier version of the backend, superseded by `hospital.py` (kept for reference).

## Running Tests

Run the test suite with Python's built-in `unittest` runner:

```bash
python -m unittest discover -s tests -v
```

## Documentation

- [Architecture & Data Structures](docs/architecture.md)
- [REST API Reference](docs/api.md)

## License

Released under the [MIT License](LICENSE).
