# HealthVault — Security Architecture

> A detailed walkthrough of how authentication, authorization, data protection,
> and file handling work in the HealthVault Flask app, and where the
> boundaries still need hardening.

---

## 1. Threat Model

HealthVault stores **Protected Health Information (PHI)**: medical records,
prescriptions, lab reports, diagnoses, treatments, blood groups, emergency
contacts. Three user roles interact with it:

| Role | Capabilities |
|------|--------------|
| **Patient** | Owns their data, uploads records, grants/revokes access to professionals, generates time-limited share links. |
| **Doctor** | Reads patient records only when a `RecordSharing` row with `status='granted'` exists for that `(patient, doctor)` pair. Writes clinical notes. |
| **Laboratory** | Same access rules as doctors. Uploads diagnostic reports to patients. |

Primary threats the design addresses:

- **Identity spoofing** — passwords are hashed, sessions are signed.
- **Unauthorized cross-tenant reads** — direct object-reference checks plus an
  explicit permission table.
- **Path traversal / file overwrite on uploads** — UUID filenames + `secure_filename`.
- **Stolen share links** — short, expiring, scoped, single-patient tokens.

Primary threats the design does **not yet** address (see §11):

- CSRF, brute-force login, 2FA, HTTPS enforcement, audit logging.

---

## 2. Authentication

### 2.1 Password hashing

Registration calls [`generate_password_hash`](app.py:387) before writing to the
`users.password` column. Werkzeug's default is **PBKDF2-HMAC-SHA256** with a
per-password salt and 600,000+ iterations (current Werkzeug default). The
stored format is self-describing, e.g. `pbkdf2:sha256:600000$<salt>$<hash>`,
so the algorithm can be upgraded transparently.

Login calls [`check_password_hash(user.password, password)`](app.py:417). This
is a **constant-time** comparison — timing side-channels cannot leak how many
bytes of the stored hash matched.

### 2.2 Password policy

The only enforced rule is **minimum 6 characters** ([app.py:374-376](app.py#L374-L376)).
There is no upper bound, no complexity requirement, no breach-list check, and
no rate limiting on the login endpoint. See §11 for recommendations.

### 2.3 Email uniqueness

Email is `unique=True, nullable=False` on `User.email` ([models.py:26](models.py#L26)),
enforced at the database layer. Registration also does an explicit pre-check
([app.py:382-384](app.py#L382-L384)) to return a friendly error before
attempting the insert.

### 2.4 Session cookies

Flask-Login sets a signed session cookie on successful [`login_user(user)`](app.py:418).
The signature uses `app.config['SECRET_KEY']`. Without a custom session
interface, Flask's default cookie config is used:

- `Secure` — **not set by default** (cookie travels over HTTP).
- `HttpOnly` — set by default (XSS cannot steal the session).
- `SameSite` — defaults to `Lax` in modern Werkzeug.

The session stores only the user ID; on every request
[`load_user(user_id)`](app.py:79-81) re-hydrates the `User` row from the
database, so server-side role or status changes take effect on the next
request without forcing logout.

### 2.5 Logout

[`/logout`](app.py:427-431) calls `logout_user()` which clears the
`user_id` from the session. There is no server-side session store, so logout
is effectively irrevocable — once the cookie is cleared, the old session
cannot be replayed.

---

## 3. Authorization

The app uses **role-based access control (RBAC)** layered on top of
**per-resource ownership checks**. There is no single "admin" role — every
authorization decision is local to the route.

### 3.1 Authentication gate

Every state-changing or PHI-reading route is protected by
[`@login_required`](app.py). Unauthenticated requests are redirected to
`/login` (configured via [`login_manager.login_view`](app.py:75)). Flask-Login
distinguishes "HTML request" vs "API request" using the `Accept` header —
browser requests get redirected, JSON clients get 401.

### 3.2 Role check

After the auth gate, role is enforced explicitly. Example
([app.py:534-555](app.py#L534-L555)):

```python
@app.route('/patient/<int:patient_id>')
@login_required
def view_patient(patient_id):
    if current_user.role not in ('patient', 'doctor', 'laboratory'):
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    # Patients can only view themselves
    if current_user.role == 'patient' and current_user.id != patient_id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    patient = Patient.query.get_or_404(patient_id)

    # Doctors / laboratories must hold an active grant
    if current_user.role in ('doctor', 'laboratory'):
        access = RecordSharing.query.filter_by(
            patient_id=patient.id,
            professional_id=current_user.id,
            status='granted'
        ).first()
        if not access:
            flash("Access denied...", 'danger')
            return redirect(url_for('dashboard'))
```

This is a textbook **defense-in-depth** pattern: even if a route accidentally
forgets one check, the role guard or the resource-ownership guard will catch
the request.

### 3.3 Direct object reference protection

Throughout the codebase, after fetching a record by ID, the handler compares
the resource's owning user to `current_user`. Examples:

| Route | Check |
|-------|-------|
| `view_patient` | `current_user.id != patient_id` rejects other patients. |
| `delete_record` | `record.patient_id != current_user.id` blocks cross-patient deletes. |
| `edit_appointment` / `cancel_appointment` | `appointment.patient_id != current_user.id`. |
| `edit_reminder` / `delete_reminder` / `complete_reminder` | `reminder.patient_id != current_user.id`. |
| `revoke_share_link` | `link.patient_id != current_user.id`. |
| `respond_access_request` / `revoke_access` | `access.patient_id != current_user.id`. |
| `view_record` | Doctors / labs must hold a `status='granted'` `RecordSharing` row. |

If an attacker guesses or enumerates IDs, these checks return 404 / redirect
without revealing whether the ID exists.

### 3.4 The `RecordSharing` permission table

`RecordSharing` ([models.py:183-206](models.py#L183-L206)) is the single source
of truth for "which professional may read which patient's records". Lifecycle:

1. **Doctor / lab requests** via [`/access/request/<patient_id>`](app.py:833-865) —
   inserts `status='pending'`.
2. **Patient approves** via [`/access/respond/<id>/approve`](app.py:911-937) —
   flips status to `'granted'`. Or rejects, which deletes the row.
3. **Patient can proactively grant** without waiting for a request via
   [`/access/grant`](app.py:868-908).
4. **Patient can revoke at any time** via
   [`/access/revoke/<access_id>`](app.py:940-957) — hard-deletes the row.
5. The DB-level `UniqueConstraint('patient_id', 'professional_id')` prevents
   duplicate rows ([models.py:201-203](models.py#L201-L203)).

Every read of patient data by a doctor/lab route joins through this table.
Removing the row is the only way to revoke access; there is no soft-delete
that could leave a "dead" grant in place.

---

## 4. Temporary Sharing Links

Patients can mint a public URL that lets anyone (no login required) view a
read-only summary of their records.

### 4.1 Token generation

[`/share/generate`](app.py:784-808) creates the link:

```python
token = secrets.token_urlsafe(32)
expires_at = datetime.utcnow() + timedelta(hours=hours)
```

`secrets.token_urlsafe(32)` returns **32 bytes of CSPRNG output** (≈ 256 bits
of entropy) URL-safe-base64-encoded. Brute-force is computationally
infeasible.

The token is stored in `SharedLink.token` ([models.py:215](models.py#L215))
with a unique index. The DB is the source of truth — there is no signed
JWT-style self-contained token, so a leaked token can be revoked by deleting
its row.

### 4.2 Expiry

Expiry options are **24, 48, or 168 hours** ([app.py:792-794](app.py#L792-L794))
— anything else falls back to 24h. Both view endpoints enforce it:

```python
if link.is_expired:
    db.session.delete(link)
    db.session.commit()
    return render_template('shared_expired.html'), 403
```

Expired links are **deleted on access**, not merely denied. This prevents
unbounded growth of stale tokens and ensures revoked/expired links cannot
be reactivated.

### 4.3 Scoping

The shared view ([app.py:960-983](app.py#L960-L983)) returns only the patient
matching `link.patient_id` — it is not a generic "view any patient" endpoint
that consults the token to decide who. The token only **authenticates** the
read; the patient ID is fixed at creation time.

For file serving via a shared link
([`/shared/<token>/file/<filename>`](app.py:986-1007)), the handler verifies
that the requested filename corresponds to a `MedicalRecord` whose
`patient_id == link.patient_id`. This prevents a leaked token from being
combined with another patient's record ID to fetch unrelated files.

---

## 5. File Upload Security

### 5.1 Allow-list of extensions

[`allowed_file`](app.py:87-89) restricts uploads to **PDF, JPG, JPEG, PNG**
only — checked by splitting on `.` and lower-casing the extension. There is
no allow-list by MIME type, but Flask's `request.files` parses the multipart
boundary itself, so client-supplied `Content-Type` lies don't bypass the
extension check.

### 5.2 Filename sanitization

```python
original_filename = secure_filename(file.filename)
unique_filename = generate_unique_filename(original_filename)
```

- `secure_filename` ([app.py:613](app.py#L613), [app.py:1082](app.py#L1082))
  strips path separators, null bytes, and leading dots — so
  `../../etc/passwd` becomes `etc_passwd`.
- `generate_unique_filename` ([app.py:92-96](app.py#L92-L96)) replaces the
  basename entirely with `uuid.uuid4().hex`. Even if `secure_filename` missed
  something, the on-disk filename has zero relationship to user input.

### 5.3 Size cap

[`MAX_CONTENT_LENGTH = 16 MB`](app.py:51) is enforced by Flask's WSGI layer.
A larger upload is rejected with HTTP 413 before the handler runs, mapped
to a friendly flash by [`file_too_large`](app.py:1383-1386).

### 5.4 Authenticated download path

Uploaded files are **never served from `/static/`**. Instead
[`/uploads/<filename>`](app.py:1158-1185) runs the same authorization checks
as the route that lists records:

```python
record = MedicalRecord.query.filter_by(file_path=filename).first_or_404()

if current_user.role == 'patient' and record.patient_id != current_user.id:
    ...access denied...
elif current_user.role in ('doctor', 'laboratory'):
    access = RecordSharing.query.filter_by(
        patient_id=record.patient_id,
        professional_id=current_user.id,
        status='granted'
    ).first()
    if not access:
        ...access denied...
```

Then `send_from_directory(app.config['UPLOAD_FOLDER'], filename)` hands the
file to Flask's safe sender, which prevents path traversal in the response
phase regardless of how the URL was crafted.

### 5.5 Storage locations

Uploads go to `uploads/` locally or `/tmp/uploads/` on Vercel
([app.py:46-49](app.py#L46-L49)) — Vercel's serverless filesystem is
read-only except for `/tmp`, so the code branches on `VERCEL`. On Vercel this
means **uploaded files are ephemeral** between cold-starts (a separate
object-store migration would be required for true persistence — not in scope
of this security doc, but worth noting).

---

## 6. Input Validation

Every state-changing handler re-validates its inputs even when the form was
rendered by the same app:

- **Registration** ([app.py:358-385](app.py#L358-L385)): required-field check,
  password ≥ 6 chars, confirm-password match, role in the allowed enum,
  email uniqueness.
- **Upload routes** ([app.py:597-616](app.py#L597-L616), [app.py:1058-1085](app.py#L1058-L1085)):
  category in the `HEALTH_RECORD_CATEGORIES` enum, file present, allowed
  extension, secure filename.
- **Appointment booking** ([app.py:1199-1227](app.py#L1199-L1227)): doctor
  exists (404), datetime parseable with explicit `try/except ValueError`.
- **Reminders** ([app.py:1294-1313](app.py#L1294-L1313)): name + date present,
  date parseable.

Inputs are consistently pulled with `request.form.get(..., '').strip()` so
trailing whitespace and empty strings normalize before validation.

---

## 7. SQL Injection

The entire data layer uses **SQLAlchemy ORM** — no raw `text()` queries
appear in `app.py`. Every filter, including the search-style uses of `.ilike()`:

```python
patients_query = patients_query.filter(Patient.full_name.ilike(f'%{search_query}%'))
```

The f-string here does **not** introduce SQL injection: SQLAlchemy compiles
`ilike(...)` into a parameter binding (`WHERE full_name ILIKE :param`) with
the value passed as a bind parameter. The `%` wildcards are SQLAlchemy's
own escape syntax inside the string literal, not SQL syntax.

This applies to every `.filter()`, `.filter_by()`, and `.ilike()` call in
the codebase.

---

## 8. Cross-Site Scripting (XSS)

All templates use Jinja2's default auto-escaping: `{{ user.full_name }}`
emits HTML-safe text. There are no `|safe` filters or `{% autoescape false %}`
blocks in the codebase. The `description` and `diagnosis` fields, which
could contain user-supplied text, are rendered through `{{ }}` and
auto-escape on output.

---

## 9. Path Traversal

Three layers prevent path traversal on uploads and downloads:

1. `secure_filename()` strips path components from user-supplied filenames.
2. The on-disk filename is a `uuid.uuid4().hex` value — completely unrelated
   to the user's filename, so even a missed sanitization wouldn't traverse.
3. `send_from_directory` ([app.py:1185](app.py#L1185), [app.py:1007](app.py#L1007))
   constructs the final path internally and rejects `..` segments.

---

## 10. Database Integrity

- **Polymorphic inheritance** (`User → Patient / Doctor / Laboratory`):
  enforced by SQLAlchemy's `polymorphic_on = role` ([models.py:31-34](models.py#L31-L34)).
  Changing a user's role after registration does not migrate the row to the
  child table, but `User.query.filter_by(role='doctor')` will return it via
  polymorphic loading.
- **Foreign keys**: every cross-table reference (`patient_id`, `doctor_id`,
  `professional_id`, `laboratory_id`) is a real `db.ForeignKey` with
  referential integrity.
- **Cascade deletes**: deleting a patient removes their records, doctor notes,
  sharing rows, appointments, and reminders ([models.py:62-64](models.py#L62-L64),
  [models.py:244](models.py#L244), [models.py:273](models.py#L273)). This
  prevents orphaned rows that could leak data.
- **Unique constraints**: email is unique on `User`; `(patient_id,
  professional_id)` is unique on `RecordSharing`.

---

## 11. Known Gaps and Hardening Recommendations

The app is a functional MVP and the security above is **real**, but the
following items are not yet implemented and would matter for a production
deployment handling real PHI:

| Area | Gap | Recommendation |
|------|-----|----------------|
| **CSRF** | No CSRF tokens on POST endpoints. Flask-Login sessions are vulnerable to cross-site form submission. | Add Flask-WTF (or `flask-seasurf`) and a CSRF token on every form, especially the destructive ones (`/access/revoke/*`, `/share/revoke/*`, `/delete_record/*`). |
| **Login brute force** | No rate limiting, no lockout, no captcha. | Add Flask-Limiter with a per-IP / per-email cap on `/login` and `/register`. |
| **Password policy** | Only ≥ 6 chars enforced. | Require ≥ 12 chars, check against HIBP, ideally support passkeys / WebAuthn. |
| **SECRET_KEY** | Default fallback `'ieee-healthcare-secret-key-2026'` is checked in. Sessions can be forged if the env var is missing. | Refuse to start without a strong `SECRET_KEY` env var. Rotate on suspected compromise. |
| **HTTPS / cookies** | `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_SAMESITE`, and `PERMANENT_SESSION_LIFETIME` are not set. | Set `SESSION_COOKIE_SECURE=True`, `SESSION_COOKIE_SAMESITE='Lax'`, and a sensible lifetime in production. |
| **Debug mode** | `app.run(debug=True)` in `app.py:1397` re-enables the Werkzeug debugger (RCE risk on exposed ports). | Run via gunicorn / uWSGI with `debug=False`. |
| **2FA** | Not implemented. | Add TOTP for doctor and laboratory accounts at minimum. |
| **Audit logging** | No record of "who viewed patient X at time T". | Add an append-only `AccessLog` table; write to it from every PHI-touching handler. |
| **Upload storage on Vercel** | `/tmp/uploads` is ephemeral. | Migrate to S3 / Supabase Storage with signed URLs. |
| **Legacy upload fallback** | `serve_upload` and `serve_shared_upload` check a legacy project `uploads/` folder if the primary one is missing — useful for migration, but a misconfigured prod box could leak old files. | Remove the fallback once all clients are on the configured `UPLOAD_FOLDER`. |
| **Spam requests** | Any logged-in doctor/lab can spam any patient with `/access/request/<id>` repeatedly. | Per-pair cooldown or per-patient daily cap. |
| **Password reset** | Not implemented. Users who forget a password have no recovery path. | Add token-based email reset with rate-limited, single-use, expiring tokens (same primitives as `SharedLink`). |
| **PHI at rest** | Database and upload folder are unencrypted. | Enable Postgres TDE / at-rest disk encryption; consider encrypting uploads with per-patient keys. |
| **Logging PHI** | Standard `flash()` messages may include names — ensure log destinations are protected. | Strip / hash PHI in logs; never log full medical record content. |

---

## 12. Quick-Reference: What Each Route Protects

| Route | Auth | Role gate | Object-level check |
|-------|------|-----------|--------------------|
| `/login`, `/register`, `/logout` | public | — | — |
| `/dashboard` | required | any | self |
| `/profile/edit` | required | patient | self |
| `/patient/<id>` | required | any | patient: self / professional: `RecordSharing(granted)` |
| `/patient/<id>/add_note` | required | doctor | `RecordSharing(granted)` implied via prior view |
| `/patient/<id>/upload_lab_report` | required | laboratory | `RecordSharing(granted)` implied via prior view |
| `/timeline`, `/health-summary`, `/qr-card`, `/health-vault*` | required | patient | self |
| `/health-vault/delete/<id>` | required | patient | `record.patient_id == self` |
| `/health-vault/view/<id>` | required | any | patient: self / professional: `RecordSharing(granted)` |
| `/uploads/<filename>` | required | any | same as view_record |
| `/share/*`, `/shared/<token>`, `/shared/<token>/file/...` | required for generate / revoke; **token for view** | — | token scoped to one patient |
| `/access/request/<id>` | required | doctor / lab | — |
| `/access/grant`, `/access/respond/<id>/...`, `/access/revoke/<id>` | required | patient | `access.patient_id == self` |
| `/appointment/*`, `/reminder/*` | required | patient | `*.patient_id == self` |

---

## 13. Summary

HealthVault's security model is built on three solid pillars:

1. **Cryptographic password storage** (PBKDF2 + salt + constant-time verify).
2. **Per-resource ownership checks** at every handler that touches PHI.
3. **High-entropy, expiring, single-patient tokens** for share links.

The three areas most worth hardening before going live are **CSRF**, **brute-force login protection**, and **a strong, mandatory `SECRET_KEY`** — these are the three that turn a working MVP into a defensible production system.