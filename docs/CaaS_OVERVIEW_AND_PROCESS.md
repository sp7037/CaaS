# CaaS — Compliance as a Service  
## Overview, Process & Admin Guide

This document describes what has been built so far, the end‑to‑end process, and **how admins configure dynamic compliance fields** (no code changes required).

---

## 1. What We Have Built

### 1.1 Purpose

**CaaS** is a **guided compliance execution system** for institutions (e.g. CBSE schools, law colleges, nursing colleges). It is **not** a SaaS marketplace. Clients log in, see their **cases**, and complete **compliance steps** (blocks of questions). What each client sees is **fully dynamic** and driven by **admin-configured rules** — different institute types, states, and case types get different checklists.

### 1.2 Technology Stack

| Component | Choice |
|-----------|--------|
| Backend | Django |
| Database | SQLite (dev) / PostgreSQL (production-ready) |
| Frontend | Django templates (server-rendered, mobile‑first) |
| Auth (clients) | Email OTP login |
| Admin | Django Admin |

### 1.3 Apps

| App | Role |
|-----|------|
| **compliance** | Core models (institute types, blocks, items, rules, cases, responses, queries), client templates, case flow |
| **otp_auth** | Email OTP login (request OTP → verify → create/login user), logout |

---

## 2. User Roles & Access

| Role | How they access | What they do |
|------|------------------|--------------|
| **Admin** | `/admin/` — username/password (superuser) | Configure institute types, authorities, states, compliance blocks, items, rules; create institutions & cases; manage queries |
| **Client** | `/auth/login/` — email OTP | View their cases, fill compliance blocks, raise queries |

- **Client login:** Email → OTP sent (console or SMTP) → enter OTP → logged in. New users are **auto-created** on first successful OTP.
- **Admin login:** Unchanged; uses Django’s built‑in auth at `/admin/`.

---

## 3. End‑to‑End Process

### 3.1 Admin Setup (One‑time / Ongoing)

1. **Master data**
   - Add **Institute Types** (e.g. CBSE School, Law College, Nursing College, Pharmacy College).
   - Add **Authorities** (Central, State, University, Council) and optionally **Institute Type–Authority** mappings.
   - Add **States** (name, code, `is_hill_state`).

2. **Compliance structure**
   - Create **Compliance Blocks** (e.g. Land & Building, Infrastructure, NOCs, Online Application).
   - Add **Compliance Items** inside each block (each item = one question/data point).
   - Define **Compliance Rules** to control **when** each item applies (by institute type, case stage, state, hill/non‑hill).

3. **Institutions & cases**
   - Create **Institutions** (name, institute type, state, district, `is_hill_area`).
   - Create **Cases** (linked to an institution, with **case stage**: New / Existing / Future Planning).

### 3.2 Client Flow

1. Open `/` → redirected to **`/auth/login/`** if not logged in.
2. **Login:** Enter email → receive OTP → enter OTP → logged in.
3. **Case list** (`/`): See all cases (currently all; later filterable by user). Each case shows **progress** (e.g. 40% complete).
4. **Case detail** (`/case/<id>/`): See **compliance steps** (blocks) with progress per block. Only blocks that have **at least one applicable item** (via rules) appear.
5. **Fill a block:** Click a block → **`/case/<id>/block/<block_id>/`**. Form shows **only items that apply** to that case (again via rules). Fields are **dynamic** (number, yes/no, text, choice, file) based on each item’s **input type**.
6. **Save:** Submissions create/update **Case Item Responses**. Progress updates.
7. **Raise query:** On case detail, use “Raise a Query” (question + optional attachment). Stored as **Query**; visible in “Recent queries” and in Admin.

**Progress disclaimer:** Progress indicates completion of **information and document submission steps only**. It does **not** represent approval, affiliation, or regulatory clearance.

### 3.3 What “Dynamic” Means

- **No hardcoded checklists.** Everything comes from **Compliance Blocks**, **Compliance Items**, and **Compliance Rules**.
- The system decides **which items** apply using:
  - **Institute type** (e.g. CBSE School)
  - **Case stage** (New / Existing / Future Planning)
  - **State** (or “all states” if rule has no state)
  - **Hill area** (institution in hill area or not; rule can be hill‑only, non‑hill‑only, or both).

Clients **never** see items that don’t apply to their case.

---

## 4. How Admins Set Dynamic Fields

Below is the **exact order** and **steps** to configure dynamic compliance. All of this is done in **Django Admin** (`/admin/`).

### 4.1 Step 1: Master Data

**Institute Types**

- **Compliance → Institute Types**
- Add e.g. `CBSE School`, `Law College`, `Nursing College`, `Pharmacy College`.
- Use **slug** (e.g. `cbse-school`); it can be auto‑filled from name.

**Authorities**

- **Compliance → Authorities**
- Add regulators: e.g. `CBSE` (Central), `State Education Board` (State), etc.
- Set **Authority type**: Central / State / University / Council.

**States**

- **Compliance → States**
- Add Indian states: **name** (e.g. `Maharashtra`), **code** (e.g. `MH`), and **is_hill_state** (e.g. True for Himachal Pradesh).

*(Optional)* **Institute Type – Authority mappings**

- **Compliance → Institute Type – Authority Mappings**
- Link which authorities apply to which institute types, and optionally limit by state (or leave state blank for “All India”).

---

### 4.2 Step 2: Compliance Blocks (Steps / Sections)

**Compliance Blocks** are the “steps” clients see (e.g. Land & Building, Infrastructure, NOCs).

- **Compliance → Compliance Blocks**
- **Name:** e.g. `Land & Building`, `Infrastructure`, `NOCs`, `Online Application Status`, `Inspection / Affiliation History`.
- **Description:** Optional; admin‑only notes or instructions.
- **Is active:** Yes.

You can add blocks in any order; they’ll be shown alphabetically by name in the client UI.

---

### 4.3 Step 3: Compliance Items (The Actual Fields)

Each **Compliance Item** is **one question or data point**. Items live **inside** a Compliance Block.

- **Compliance → Compliance Items** (or add via **Compliance Blocks → inline items**).

For each item set:

| Field | Purpose | Example |
|-------|---------|---------|
| **Compliance block** | Which “step” it belongs to | Land & Building |
| **Label** | Question or prompt shown to client | `Total land available (in acres)` |
| **Input type** | How the client answers | Number / Yes–No / Text / Choice / File |
| **Help text** | Optional guidance | “Include only owned land.” |
| **Unit** | Optional unit | `acres`, `sq.m` |
| **Min value / Max value** | For **number** items | 0, 100 |
| **Is mandatory** | Whether the item must be filled | Yes/No |

**Input types:**

- **Number** → numeric input; optional min/max.
- **Yes / No** → dropdown Yes / No.
- **Text** → textarea.
- **Choice** → Choice inputs currently support **free‑text** choices; predefined option lists may be added later per item.
- **File** → file upload (e.g. PDF, images).

**Not Applicable (future):** Some checklist items may not apply, apply later, or be conditionally exempt. **Compliance Item** / **Case Item Response** may later support a “Not Applicable” response with justification. Admins may later allow “Not Applicable” responses **with justification**, where permitted, to avoid false negatives.

These **are** your “dynamic fields”: the client form renders the right input (number, yes/no, text, etc.) based on **input type**. No code change needed when you add or edit items.

---

### 4.4 Step 4: Compliance Rules (When Does Each Item Apply?)

**Compliance Rules** define **when** a **Compliance Item** is shown. Without a rule, an item never appears in the client flow.

- **Compliance → Compliance Rules**

For each rule set:

| Field | Meaning |
|-------|---------|
| **Institute type** | e.g. CBSE School, Law College |
| **Case stage** | New Institution / Existing Institution / Future Planning |
| **State** | Specific state (e.g. Maharashtra) or **blank** = **all states** |
| **Hill applicable** | Hill areas only / Non‑hill only / **Both** |
| **Compliance item** | The item this rule applies to |
| **Required** | Whether the item is required (default True) |

**Examples:**

1. **“Total land (acres)”** for **CBSE School**, **New Institution**, **all states**, **both** hill and non‑hill  
   → Every new‑institution CBSE case sees this item, regardless of state or hill area.

2. **“Hill area NOC”** for **CBSE School**, **New Institution**, **Himachal Pradesh** only, **hill only**  
   → Only CBSE new‑institution cases in HP **and** in a hill area see this item.

3. **“State-specific form”** for **Law College**, **Existing Institution**, **Maharashtra** only, **both**  
   → Only existing law colleges in Maharashtra see this item.

**Important:**  

- **One rule per (institute type, case stage, state, hill, item)**. To show the same item in multiple scenarios (e.g. multiple states), add **multiple rules** (one per scenario).
- The client flow **never** shows items that have **no** matching rule for their case’s institute type, case stage, state, and hill flag.

---

### 4.5 Step 5: Institutions & Cases

**Institutions**

- **Compliance → Institutions**
- **Name**, **Institute type**, **State**, **District**, **Is hill area** (yes/no).

**Cases**

- **Compliance → Cases**
- **Institution**, **Case stage** (New / Existing / Future Planning), **Status** (Open, Under Review, On Hold, Closed).

When a client opens a case, the system:

1. Reads **institute type**, **state**, **is_hill_area** from the **institution**, and **case_stage** from the **case**.
2. Finds all **Compliance Rules** matching that combination (including “all states” and “both” hill/non‑hill).
3. Collects the **Compliance Items** from those rules.
4. Groups them by **Compliance Block** and shows only those blocks that have at least one applicable item.

So **dynamic fields** = **Compliance Items** whose **Compliance Rules** match the current case.

---

## 5. Recommended Admin Setup Order

1. **Institute Types** → **States** → **Authorities** (and optionally Institute Type–Authority mappings).
2. **Compliance Blocks** (e.g. Land & Building, Infrastructure, NOCs, Online Application, Summary).
3. **Compliance Items** inside each block (label, input type, unit, min/max, mandatory, etc.).
4. **Compliance Rules** (link each item to institute type + case stage + state + hill logic).
5. **Institutions** (real or sample schools/colleges).
6. **Cases** (one or more per institution).

After that, clients can log in via OTP, see their cases, and complete the applicable compliance steps.  

**“No case pending”** means either:

- No **Case** exists yet, or  
- Cases exist but the current user has no cases assigned.

**User–case linking:** User–case ownership/assignment is **intentionally deferred to Phase‑2**, once real client usage patterns are observed. Today all cases are visible to any logged‑in client; filtering by assigned user will be added later. This reflects an intentional architectural choice, not incompleteness.

---

## 6. URLs Quick Reference

| URL | Purpose |
|-----|---------|
| `/` | Case list (login required) |
| `/auth/login/` | Email OTP login |
| `/auth/verify/` | Enter OTP (after requesting) |
| `/auth/logout/` | Logout |
| `/admin/` | Django Admin (superuser) |
| `/case/<id>/` | Case detail (steps, progress, queries) |
| `/case/<id>/block/<block_id>/` | Fill compliance block (dynamic form) |
| `/case/<id>/query/` | POST “Raise a Query” |

---

## 7. OTP & Email

- **Login:** `/auth/login/` → email → OTP (console or SMTP) → `/auth/verify/` → enter OTP → redirect to `/`.
- **Email:** Configure via env vars (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, etc.). See **`EMAIL_SETUP.md`** in the project root.
- **Console (dev):** If `DEBUG=True` and `EMAIL_HOST` is not set, OTP is printed in the terminal.

---

## 8. Summary

| What | How |
|------|-----|
| **Dynamic fields** | **Compliance Items** (label, input type, unit, min/max, mandatory) inside **Compliance Blocks**. |
| **When they apply** | **Compliance Rules** (institute type, case stage, state, hill). |
| **Where admins set them** | Django Admin → Compliance → Blocks, Items, Rules. |
| **Client experience** | Log in (OTP) → case list → case detail → fill blocks → raise queries. |
| **No code changes** | Add/edit blocks, items, and rules in Admin; client forms and applicability update automatically. |

---

## 9. Admin Quick-Start Checklist

Use this when setting up a new compliance flow (e.g. CBSE School, New Institution):

| # | Action | Where in Admin |
|---|--------|----------------|
| 1 | Add institute type (e.g. CBSE School) | Compliance → Institute types |
| 2 | Add states (e.g. MH, KA, HP with is_hill_state) | Compliance → States |
| 3 | Add authorities (optional) | Compliance → Authorities |
| 4 | Create blocks (Land & Building, NOCs, etc.) | Compliance → Compliance blocks |
| 5 | Add items to each block (label, input type, unit, mandatory) | Compliance → Compliance items (or inline on block) |
| 6 | For each item, add rules: institute type + case stage + state + hill | Compliance → Compliance rules |
| 7 | Create an institution (name, type, state, district, hill) | Compliance → Institutions |
| 8 | Create a case (institution, case stage, status) | Compliance → Cases |

Then log in as client (OTP), open `/`, and you should see the case and its compliance steps.

---

*Generated for CaaS. For email/SMTP setup, see `EMAIL_SETUP.md`.*
