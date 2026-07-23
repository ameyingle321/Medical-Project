import os
import io
import uuid
import secrets
import json
import base64
import logging
from datetime import datetime, timedelta, timezone
from flask import Flask, render_template, redirect, url_for, request, flash, send_from_directory, jsonify, abort, Response
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFProtect, generate_csrf
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv is optional; env vars may be set externally
from models import db, cache, User, Patient, Doctor, Laboratory, MedicalRecord, HEALTH_RECORD_CATEGORIES, DoctorNote, SharedLink, RecordSharing, Appointment, BloodTestReminder
from utils.auth import patient_required, roles_required, patient_must_own, professional_with_grant
from utils.helpers import (
    ALLOWED_EXTENSIONS, ALLOWED_MIME_TYPES,
    allowed_file, generate_unique_filename, validate_upload_mime,
    build_health_timeline, build_health_summary, build_checkup_alerts,
    generate_qr_code_base64, invalidate_patient_cache,
)
from utils.audit import log_access
from utils.security import validate_password_strength

# ---------------------------------------------------------------------------
# Environment helpers
# ---------------------------------------------------------------------------
IS_PRODUCTION = os.environ.get('FLASK_ENV') == 'production'


def _resolve_secret_key():
    """Return a strong SECRET_KEY. In production the env var is required;
    in development an ephemeral random key is generated each startup so local
    dev "just works" without forcing every developer to set one.
    """
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    if IS_PRODUCTION:
        raise RuntimeError(
            "SECRET_KEY environment variable is required when FLASK_ENV=production. "
            "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    fallback = secrets.token_hex(32)
    print('[dev] Generated ephemeral SECRET_KEY (sessions reset on restart).')
    return fallback


# ---------------------------------------------------------------------------
# App Configuration
# ---------------------------------------------------------------------------
app = Flask(__name__, template_folder='frontend')
app.config['SECRET_KEY'] = _resolve_secret_key()

# Session cookie hardening
app.config['SESSION_COOKIE_SECURE'] = IS_PRODUCTION
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=2)
app.config['REMEMBER_COOKIE_SECURE'] = IS_PRODUCTION
app.config['REMEMBER_COOKIE_HTTPONLY'] = True
app.config['REMEMBER_COOKIE_SAMESITE'] = 'Lax'
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=7)

# Database Configuration (PostgreSQL support, with fallback to SQLite)
db_url = os.environ.get('DATABASE_URL')
if db_url:
    # Flask-SQLAlchemy with modern SQLAlchemy versions requires postgresql:// instead of postgres://
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = db_url
    # When using a Postgres pooler in transaction mode (PgBouncer / Supabase
    # Shared Pooler on port 6543), connections are rotated between clients,
    # so server-side prepared statements can collide. Disable psycopg2's
    # client-side prepared-statement mechanism to avoid "prepared statement
    # does not exist" errors. Safe for direct connections too.
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'connect_args': {'prepare_threshold': None},
    }
else:
    # If running on Vercel, use a writable /tmp SQLite database, otherwise local instance path
    if os.environ.get('VERCEL'):
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:////tmp/healthcare.db'
    else:
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///healthcare.db'

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# File upload configuration (Use /tmp/uploads on Vercel to bypass read-only filesystem)
if os.environ.get('VERCEL'):
    UPLOAD_FOLDER = '/tmp/uploads'
else:
    UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')

ALLOWED_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png'}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB limit

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH

# Create uploads folder dynamically
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Initialize SQLAlchemy
db.init_app(app)

# ---------------------------------------------------------------------------
# Phase 4 — Flask-Migrate (Alembic) for schema migrations
# ---------------------------------------------------------------------------
# In production, schema changes must go through `flask db migrate` + `flask db
# upgrade` rather than db.create_all(), so this app supports both flows:
#   - Fresh dev DBs use db.create_all() below (no migration history needed).
#   - Production Postgres / Supabase runs `flask db upgrade` at deploy time.
# ---------------------------------------------------------------------------
from flask_migrate import Migrate
migrate = Migrate(app, db)

# ---------------------------------------------------------------------------
# Phase 4 — Flask-Caching for expensive aggregations
# ---------------------------------------------------------------------------
# SimpleCache (in-process, no extra dependency) is fine for dev; production
# should swap to RedisCaching for cross-process consistency. Keyed on the
# caller (current_user.id + day) so we never leak data between accounts.
cache.init_app(app, config={'CACHE_TYPE': 'SimpleCache', 'CACHE_DEFAULT_TIMEOUT': 60})


# Safe database table initialization (Runs on cold start/import on serverless)
with app.app_context():
    try:
        db.create_all()
        print(' * Database tables verified/created successfully.')
    except Exception as e:
        print(f' * Warning: Automatic database initialization failed: {e}')

# ---------------------------------------------------------------------------
# Flask-Login Setup
# ---------------------------------------------------------------------------
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'warning'

# ---------------------------------------------------------------------------
# HTTP security headers (Flask-Talisman)
# ---------------------------------------------------------------------------
# CSP allows inline styles/scripts for now (theme init + per-page styles live
# in <style> blocks). Phase 5b will extract these to static files and tighten.
talisman = Talisman(
    app,
    force_https=IS_PRODUCTION,
    content_security_policy={
        'default-src': "'self'",
        'img-src': "'self' data: blob:",
        'style-src': "'self' 'unsafe-inline' https://fonts.googleapis.com",
        'script-src': "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        'font-src': "'self' https://fonts.gstatic.com data:",
        'connect-src': "'self'",
        'frame-ancestors': "'none'",
        'base-uri': "'self'",
        'form-action': "'self'",
    },
    frame_options='DENY',
    x_content_type_options=True,
    referrer_policy='strict-origin-when-cross-origin',
)


# ---------------------------------------------------------------------------
# Application logger (used by Phase 3 audit logging and other diagnostic
# output). Falls back to stdout in dev; production should configure a
# file handler via env-driven logging config.
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO if not IS_PRODUCTION else logging.WARNING,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)
app.logger.setLevel(logging.INFO if not IS_PRODUCTION else logging.WARNING)


# ---------------------------------------------------------------------------
# Phase 3 — CSRF protection + Rate limiting
# ---------------------------------------------------------------------------
csrf = CSRFProtect(app)

# Make csrf_token() available in all Jinja templates automatically
@app.context_processor
def inject_csrf_token():
    return {'csrf_token': generate_csrf}


limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri='memory://',
    headers_enabled=True,
    enabled=IS_PRODUCTION or os.environ.get('ENABLE_RATE_LIMITS') == '1',
)


# Exempt static endpoint from rate limiting (browser fetches CSS/JS/fonts)
limiter.exempt(lambda: request.endpoint == 'static')


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------
# Helpers moved to utils/helpers.py and utils/auth.py — see imports above.


# Routes — Authentication
# ---------------------------------------------------------------------------
@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))


@app.route('/register', methods=['GET', 'POST'])
@limiter.limit("10 per hour")
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        role = request.form.get('role', 'patient')

        # Phase 5a — re-render the form with inline errors and pre-filled
        # values instead of flash-and-redirect, so the user doesn't lose
        # what they typed. The password is intentionally NOT preserved.
        def _render_with_error(reason, generic_msg, password_error=False, confirm_error=False):
            app.logger.info('register failed for email=%s: %s', email, reason)
            flash(generic_msg, 'danger')
            return render_template(
                'register.html',
                form_data={
                    'full_name': full_name,
                    'email': email,
                    'role': role,
                },
                errors={
                    'password': msg if password_error else None,
                    'confirm_password': 'Passwords do not match.' if confirm_error else None,
                },
            )

        if not full_name or not email or not password:
            return _render_with_error('missing fields', 'Please fill in all required fields.')
        if password != confirm_password:
            return _render_with_error('password mismatch', 'Registration failed. Please check your details and try again.',
                                       confirm_error=True)

        ok, msg = validate_password_strength(password)
        if not ok:
            return _render_with_error('weak password: ' + (msg or ''),
                                       msg or 'Registration failed. Please check your details and try again.',
                                       password_error=True)

        if role not in ('patient', 'doctor', 'laboratory'):
            return _render_with_error('invalid role', 'Please select a valid role.')

        # Pre-check email availability — do NOT flash distinct message.
        if User.query.filter_by(email=email).first():
            return _render_with_error('email exists', 'Registration failed. Please check your details and try again.')

        # Create user with polymorphic subclass
        hashed_password = generate_password_hash(password)
        if role == 'patient':
            new_user = Patient(full_name=full_name, email=email, password=hashed_password, role=role)
        elif role == 'doctor':
            new_user = Doctor(full_name=full_name, email=email, password=hashed_password, role=role)
        elif role == 'laboratory':
            new_user = Laboratory(full_name=full_name, email=email, password=hashed_password, role=role)
        else:
            new_user = User(full_name=full_name, email=email, password=hashed_password, role=role)

        db.session.add(new_user)
        db.session.commit()

        log_access('register_success', target_type='user', target_id=new_user.id, extra={'role': role})
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute;30 per hour")
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        user = User.query.filter_by(email=email).first()

        # Phase 3 — account lockout (5 fails → 15 min lockout)
        if user and user.is_locked:
            app.logger.warning('login attempt on locked account: %s', email)
            flash('Account temporarily locked due to repeated failed attempts. Try again in 15 minutes.', 'warning')
            return render_template('login.html', form_data={'email': email})

        # Phase 3 — timing equalization: run PBKDF2 even when user is None.
        # This prevents an attacker from distinguishing "unknown email"
        # from "wrong password" via response time.
        from werkzeug.security import check_password_hash as _cph
        dummy_hash = (
            "pbkdf2:sha256:600000$abcdefghijklmnop$"
            "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        )
        hash_to_check = user.password if user else dummy_hash
        password_ok = _cph(hash_to_check, password)

        if user and password_ok:
            # Reset lockout on success
            if user.failed_login_attempts and user.failed_login_attempts > 0:
                user.failed_login_attempts = 0
                user.locked_until = None
                db.session.commit()
            login_user(user)
            log_access('login_success', target_type='user', target_id=user.id)
            flash(f'Welcome back, {user.full_name}!', 'success')
            return redirect(url_for('dashboard'))
        else:
            # Phase 3 — increment failure counter; lock at 5
            if user:
                user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
                if user.failed_login_attempts >= 5:
                    user.locked_until = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=15)
                    app.logger.warning('account locked due to %d failed logins: %s', user.failed_login_attempts, email)
                db.session.commit()
            log_access('login_failure', target_type='user', target_id=user.id if user else None,
                       extra={'email_provided': email})
            # Generic message — does NOT distinguish "no such email" from "wrong password".
            # Render the form again with the email pre-filled so the user doesn't
            # lose what they typed (Phase 5a).
            flash('Invalid email or password.', 'danger')
            return render_template('login.html', form_data={'email': email})

    return render_template('login.html')


@app.route('/logout')
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))


# ---------------------------------------------------------------------------
# Routes — Dashboards
# ---------------------------------------------------------------------------
@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.role == 'patient':
        profile = current_user

        # Phase 4 — replace 3 separate count queries with one GROUP BY.
        # This drops patient-dashboard from ~22 SQL queries to ~5.
        from sqlalchemy import func
        row = db.session.query(
            func.sum(
                db.case(
                    (MedicalRecord.laboratory_id.is_(None), 1),
                    else_=0
                )
            ).label('record_count'),
            func.sum(
                db.case(
                    (MedicalRecord.laboratory_id.isnot(None), 1),
                    else_=0
                )
            ).label('lab_reports_count'),
        ).filter(MedicalRecord.patient_id == current_user.id).one()
        record_count = int(row.record_count or 0)
        lab_reports_count = int(row.lab_reports_count or 0)
        doctor_notes_count = DoctorNote.query.filter_by(patient_id=current_user.id).count()

        # Health summary for dashboard
        health_summary = build_health_summary(current_user.id)
        checkup_alerts = build_checkup_alerts(current_user.id)

        # Phase 4 — only fetch doctors / labs that this patient has actually
        # shared with (any status). Avoids loading the entire directory.
        shared_professional_ids = {
            rs.professional_id for rs in
            RecordSharing.query.filter_by(patient_id=current_user.id).all()
        }
        if shared_professional_ids:
            doctors = Doctor.query.filter(Doctor.id.in_(shared_professional_ids)).order_by(Doctor.full_name).all()
            laboratories = Laboratory.query.filter(Laboratory.id.in_(shared_professional_ids)).order_by(Laboratory.full_name).all()
        else:
            doctors, laboratories = [], []

        active_accesses = RecordSharing.query.filter_by(patient_id=current_user.id, status='granted').all()
        pending_requests = RecordSharing.query.filter_by(patient_id=current_user.id, status='pending').all()

        # Appointments and reminders
        upcoming_appointments = Appointment.query.filter_by(patient_id=current_user.id).filter(Appointment.status == 'Upcoming').order_by(Appointment.appointment_date.asc()).all()
        blood_test_reminders = BloodTestReminder.query.filter_by(patient_id=current_user.id, completed=False).order_by(BloodTestReminder.scheduled_date.asc()).all()

        return render_template('dashboard_patient.html', profile=profile, record_count=record_count,
                               doctor_notes_count=doctor_notes_count, lab_reports_count=lab_reports_count,
                               health_summary=health_summary, checkup_alerts=checkup_alerts,
                               doctors=doctors, laboratories=laboratories,
                               active_accesses=active_accesses, pending_requests=pending_requests,
                               upcoming_appointments=upcoming_appointments,
                               blood_test_reminders=blood_test_reminders)
    elif current_user.role == 'doctor':
        search_query = request.args.get('search', '').strip()
        patients_query = Patient.query
        if search_query:
            if search_query.isdigit():
                patients_query = patients_query.filter(Patient.id == int(search_query))
            else:
                patients_query = patients_query.filter(Patient.full_name.ilike(f'%{search_query}%'))
        patients = patients_query.all()
        
        # Attach access control status to each patient
        access_map = {a.patient_id: a for a in RecordSharing.query.filter_by(professional_id=current_user.id).all()}
        for p in patients:
            p.access_control = access_map.get(p.id)

        notes_count = DoctorNote.query.filter_by(doctor_id=current_user.id).count()
        return render_template('dashboard_doctor.html', patients=patients,
                               notes_count=notes_count, search_query=search_query)
    elif current_user.role == 'laboratory':
        search_query = request.args.get('search', '').strip()
        patients_query = Patient.query
        if search_query:
            if search_query.isdigit():
                patients_query = patients_query.filter(Patient.id == int(search_query))
            else:
                patients_query = patients_query.filter(Patient.full_name.ilike(f'%{search_query}%'))
        patients = patients_query.all()

        # Attach access control status to each patient
        access_map = {a.patient_id: a for a in RecordSharing.query.filter_by(professional_id=current_user.id).all()}
        for p in patients:
            p.access_control = access_map.get(p.id)

        reports_count = MedicalRecord.query.filter_by(laboratory_id=current_user.id).count()
        return render_template('dashboard_laboratory.html', patients=patients,
                               search_query=search_query, reports_count=reports_count)
    else:
        flash('Unknown role.', 'danger')
        return redirect(url_for('login'))


# ---------------------------------------------------------------------------
# Routes — Patient Profile Management
# ---------------------------------------------------------------------------
@app.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def edit_profile():
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    profile = current_user

    if request.method == 'POST':
        profile.age = request.form.get('age', type=int)
        profile.gender = request.form.get('gender', '').strip()
        profile.blood_group = request.form.get('blood_group', '').strip()
        profile.emergency_contact = request.form.get('emergency_contact', '').strip()
        db.session.commit()
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('dashboard'))

    return render_template('edit_profile.html', profile=profile)


@app.route('/patient/<int:patient_id>')
@login_required
def view_patient(patient_id):
    if current_user.role not in ('patient', 'doctor', 'laboratory'):
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    # If patient, they can only view their own profile
    if current_user.role == 'patient' and current_user.id != patient_id:
        log_access('view_patient_denied', target_type='patient', target_id=patient_id,
                   extra={'reason': 'patient_id_mismatch'})
        abort(403)

    patient = Patient.query.get_or_404(patient_id)

    # Access control check for doctors/laboratories
    if current_user.role in ('doctor', 'laboratory'):
        access = RecordSharing.query.filter_by(
            patient_id=patient.id,
            professional_id=current_user.id,
            status='granted'
        ).first()
        if not access:
            # Phase 3 — do NOT echo patient name to unauthorized caller
            log_access('view_patient_denied', target_type='patient', target_id=patient.id,
                       extra={'reason': 'no_grant'})
            abort(403)

    profile = patient
    records = MedicalRecord.query.filter_by(patient_id=patient.id, laboratory_id=None).order_by(MedicalRecord.upload_date.desc()).all()
    doctor_notes = DoctorNote.query.filter_by(patient_id=patient.id).order_by(DoctorNote.created_at.desc()).all()
    lab_reports = MedicalRecord.query.filter(MedicalRecord.patient_id == patient.id, MedicalRecord.laboratory_id.isnot(None)).order_by(MedicalRecord.upload_date.desc()).all()
    log_access('view_patient', target_type='patient', target_id=patient.id)
    return render_template('view_patient.html', patient=patient, profile=profile,
                           records=records, doctor_notes=doctor_notes, lab_reports=lab_reports,
                           categories=HEALTH_RECORD_CATEGORIES)


@app.route('/patient/<int:patient_id>/add_note', methods=['POST'])
@login_required
def add_doctor_note(patient_id):
    if current_user.role != 'doctor':
        log_access('add_note_denied', target_type='patient', target_id=patient_id,
                   extra={'reason': 'not_doctor'})
        abort(403)

    patient = Patient.query.get_or_404(patient_id)

    # Phase 3 — stale-grant re-check. A doctor whose access was revoked must
    # not be able to insert new notes for a patient.
    access = RecordSharing.query.filter_by(
        patient_id=patient.id,
        professional_id=current_user.id,
        status='granted'
    ).first()
    if not access:
        log_access('add_note_denied', target_type='patient', target_id=patient.id,
                   extra={'reason': 'no_grant'})
        abort(403)

    diagnosis = request.form.get('diagnosis', '').strip()
    treatment = request.form.get('treatment', '').strip()
    prescription = request.form.get('prescription', '').strip()

    if not diagnosis and not treatment and not prescription:
        flash('Cannot save an empty note.', 'warning')
    else:
        note = DoctorNote(patient_id=patient.id, doctor_id=current_user.id, diagnosis=diagnosis, treatment=treatment, prescription=prescription)
        db.session.add(note)
        db.session.commit()
        invalidate_patient_cache(patient.id)
        log_access('add_note_success', target_type='doctor_note', target_id=note.id,
                   patient_id=patient.id)
        flash('Doctor note added successfully.', 'success')

    return redirect(url_for('view_patient', patient_id=patient.id))


@app.route('/patient/<int:patient_id>/upload_lab_report', methods=['POST'])
@login_required
def upload_lab_report(patient_id):
    if current_user.role != 'laboratory':
        log_access('upload_lab_denied', target_type='patient', target_id=patient_id,
                   extra={'reason': 'not_lab'})
        abort(403)

    patient = Patient.query.get_or_404(patient_id)

    # Phase 3 — stale-grant re-check (same as add_doctor_note)
    access = RecordSharing.query.filter_by(
        patient_id=patient.id,
        professional_id=current_user.id,
        status='granted'
    ).first()
    if not access:
        log_access('upload_lab_denied', target_type='patient', target_id=patient.id,
                   extra={'reason': 'no_grant'})
        abort(403)

    report_type = request.form.get('category', '').strip()
    description = request.form.get('description', '').strip()
    file = request.files.get('file')

    if not report_type or report_type not in HEALTH_RECORD_CATEGORIES:
        flash('Please select a valid category.', 'danger')
        return redirect(url_for('view_patient', patient_id=patient.id))

    if not file or file.filename == '':
        flash('Please select a file to upload.', 'danger')
        return redirect(url_for('view_patient', patient_id=patient.id))

    if not allowed_file(file.filename):
        flash('Invalid file type. Only PDF, JPG, and PNG files are allowed.', 'danger')
        return redirect(url_for('view_patient', patient_id=patient.id))

    # Phase 3 — magic-byte validation (real MIME sniffing, not just extension)
    mime_ok, detected_mime = validate_upload_mime(file)
    if not mime_ok:
        app.logger.warning('upload rejected, bad MIME: filename=%s detected=%s', file.filename, detected_mime)
        flash('File content does not match its extension. Only PDF, JPG, and PNG files are allowed.', 'danger')
        return redirect(url_for('view_patient', patient_id=patient.id))

    original_filename = secure_filename(file.filename)
    unique_filename = generate_unique_filename(original_filename)
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
    file.save(file_path)

    report = MedicalRecord(
        patient_id=patient.id,
        laboratory_id=current_user.id,
        title=f"{report_type} Report",
        category=report_type,
        description=description,
        file_path=unique_filename
    )
    db.session.add(report)
    db.session.commit()
    invalidate_patient_cache(patient.id)
    log_access('upload_lab_success', target_type='medical_record', target_id=report.id,
               patient_id=patient.id, extra={'mime': detected_mime})
    flash('Lab report uploaded successfully.', 'success')

    return redirect(url_for('view_patient', patient_id=patient.id))


# ---------------------------------------------------------------------------
# Routes — Smart Health Timeline (Feature 1)
# ---------------------------------------------------------------------------
@app.route('/timeline')
@login_required
def health_timeline():
    """Display a unified chronological timeline of all patient health events."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    # Get query parameters
    search_query = request.args.get('search', '').strip()
    type_filter = request.args.get('type', 'all').strip()
    sort_order = request.args.get('sort', 'desc').strip()

    # Get all events
    timeline = build_health_timeline(current_user.id)

    # Apply search filter (matching title, subtitle, or description case-insensitively)
    if search_query:
        query_lower = search_query.lower()
        timeline = [
            e for e in timeline 
            if query_lower in e['title'].lower() 
            or query_lower in e['description'].lower()
            or query_lower in e['subtitle'].lower()
        ]

    # Apply type filter
    if type_filter and type_filter != 'all':
        timeline = [e for e in timeline if e['type'] == type_filter]

    # Apply sort order
    if sort_order == 'asc':
        timeline.sort(key=lambda x: x['date'], reverse=False)
    else:
        timeline.sort(key=lambda x: x['date'], reverse=True)

    return render_template('timeline.html', 
                           timeline=timeline,
                           search_query=search_query,
                           type_filter=type_filter,
                           sort_order=sort_order)


# ---------------------------------------------------------------------------
# Routes — Health Summary (Feature 2) & Checkup Alerts (Feature 3)
# ---------------------------------------------------------------------------
@app.route('/health-summary')
@login_required
def health_summary_page():
    """Display the complete health summary, checkup alerts, and QR card."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    profile = current_user
    health_summary = build_health_summary(current_user.id)
    checkup_alerts = build_checkup_alerts(current_user.id)

    # Generate QR code (Feature 4)
    # Build latest diagnosis for "Known Conditions"
    latest_note = DoctorNote.query.filter(
        DoctorNote.patient_id == current_user.id,
        DoctorNote.diagnosis.isnot(None),
        DoctorNote.diagnosis != ''
    ).order_by(DoctorNote.created_at.desc()).first()

    qr_data = {
        'name': current_user.full_name,
        'blood_group': profile.blood_group if profile and profile.blood_group else 'Not set',
        'emergency_contact': profile.emergency_contact if profile and profile.emergency_contact else 'Not set',
        'known_conditions': latest_note.diagnosis[:200] if latest_note else 'None recorded',
    }
    qr_code_base64 = generate_qr_code_base64(qr_data)

    # Active shared links
    active_links = SharedLink.query.filter(
        SharedLink.patient_id == current_user.id,
        SharedLink.expires_at > datetime.now(timezone.utc).replace(tzinfo=None)
    ).order_by(SharedLink.created_at.desc()).all()

    # Appointments and reminders
    upcoming_appointments = Appointment.query.filter_by(patient_id=current_user.id).filter(Appointment.status == 'Upcoming').order_by(Appointment.appointment_date.asc()).all()
    blood_test_reminders = BloodTestReminder.query.filter_by(patient_id=current_user.id, completed=False).order_by(BloodTestReminder.scheduled_date.asc()).all()

    # Fetch recent medical records for Health Summary Dashboard
    latest_prescription_rec = MedicalRecord.query.filter(
        MedicalRecord.patient_id == current_user.id,
        MedicalRecord.category == 'Prescription'
    ).order_by(MedicalRecord.upload_date.desc()).first()

    latest_lab_rec = MedicalRecord.query.filter(
        MedicalRecord.patient_id == current_user.id,
        MedicalRecord.category == 'Blood Test'
    ).order_by(MedicalRecord.upload_date.desc()).first()

    latest_scan_rec = MedicalRecord.query.filter(
        MedicalRecord.patient_id == current_user.id,
        MedicalRecord.category.in_(['X-Ray', 'MRI', 'CT Scan', 'Ultrasound'])
    ).order_by(MedicalRecord.upload_date.desc()).first()

    return render_template('health_summary.html',
                           profile=profile,
                           summary=health_summary,
                           alerts=checkup_alerts,
                           qr_code=qr_code_base64,
                           qr_data=qr_data,
                           active_links=active_links,
                           now=datetime.now(timezone.utc).replace(tzinfo=None),
                           upcoming_appointments=upcoming_appointments,
                           blood_test_reminders=blood_test_reminders,
                           latest_prescription=latest_prescription_rec,
                           latest_lab=latest_lab_rec,
                           latest_scan=latest_scan_rec)


# ---------------------------------------------------------------------------
# Routes — Emergency QR Card (Feature 4)
# ---------------------------------------------------------------------------
@app.route('/qr-card')
@login_required
def qr_card():
    """Generate and display the Emergency Health QR Card."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    profile = current_user

    latest_note = DoctorNote.query.filter(
        DoctorNote.patient_id == current_user.id,
        DoctorNote.diagnosis.isnot(None),
        DoctorNote.diagnosis != ''
    ).order_by(DoctorNote.created_at.desc()).first()

    qr_data = {
        'name': current_user.full_name,
        'blood_group': profile.blood_group if profile and profile.blood_group else 'Not set',
        'emergency_contact': profile.emergency_contact if profile and profile.emergency_contact else 'Not set',
        'known_conditions': latest_note.diagnosis[:200] if latest_note else 'None recorded',
    }
    qr_code_base64 = generate_qr_code_base64(qr_data)

    return render_template('qr_card.html', qr_code=qr_code_base64, qr_data=qr_data, profile=profile)


# ---------------------------------------------------------------------------
# Routes — Temporary Record Sharing (Feature 5)
# ---------------------------------------------------------------------------
@app.route('/share/generate', methods=['POST'])
@login_required
def generate_share_link():
    """Generate a temporary sharing link for patient records."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    expiry_hours = request.form.get('expiry', '24')
    expiry_map = {'24': 24, '48': 48, '168': 168}  # 168 = 7 days
    hours = expiry_map.get(expiry_hours, 24)

    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=hours)

    link = SharedLink(
        patient_id=current_user.id,
        token=token,
        expires_at=expires_at
    )
    db.session.add(link)
    db.session.commit()

    flash(f'Sharing link generated successfully! It will expire in {hours} hours.', 'success')
    return redirect(url_for('health_summary_page'))


@app.route('/share/revoke/<int:link_id>', methods=['POST'])
@login_required
def revoke_share_link(link_id):
    """Revoke (delete) a sharing link before its expiry."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    link = SharedLink.query.get_or_404(link_id)
    if link.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    db.session.delete(link)
    db.session.commit()
    flash('Sharing link has been revoked.', 'success')
    return redirect(url_for('health_summary_page'))


# ---------------------------------------------------------------------------
# Routes — Document Access Control
# ---------------------------------------------------------------------------
@app.route('/access/request/<int:patient_id>', methods=['POST'])
@login_required
def request_access(patient_id):
    """Allow doctors or laboratories to request access to a patient's records."""
    if current_user.role not in ('doctor', 'laboratory'):
        flash('Access denied. Only doctors and laboratories can request access.', 'danger')
        return redirect(url_for('dashboard'))

    patient = Patient.query.get_or_404(patient_id)

    # Check if access already exists or is pending
    existing_access = RecordSharing.query.filter_by(
        patient_id=patient.id,
        professional_id=current_user.id
    ).first()

    if existing_access:
        if existing_access.status == 'granted':
            flash('You already have access to this patient\'s records.', 'info')
        elif existing_access.status == 'pending':
            flash('Your access request is already pending approval.', 'warning')
        else:
            existing_access.status = 'pending'
            existing_access.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.session.commit()
            flash('Access request re-submitted successfully.', 'success')
    else:
        # Create new pending request
        new_request = RecordSharing(
            patient_id=patient.id,
            professional_id=current_user.id,
            status='pending'
        )
        db.session.add(new_request)
        db.session.commit()
        flash('Access request submitted successfully.', 'success')

    return redirect(url_for('dashboard'))


@app.route('/access/grant', methods=['POST'])
@login_required
def grant_access():
    """Allow patients to directly grant access to a specific doctor or laboratory."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    professional_id = request.form.get('professional_id', type=int)
    if not professional_id:
        flash('Please select a doctor or laboratory to grant access.', 'danger')
        return redirect(url_for('dashboard'))

    professional = User.query.get_or_404(professional_id)
    if professional.role not in ('doctor', 'laboratory'):
        flash('Invalid professional selected.', 'danger')
        return redirect(url_for('dashboard'))

    existing_access = RecordSharing.query.filter_by(
        patient_id=current_user.id,
        professional_id=professional.id
    ).first()

    if existing_access:
        if existing_access.status == 'granted':
            flash(f'Access has already been granted to {professional.full_name}.', 'info')
        else:
            existing_access.status = 'granted'
            db.session.commit()
            flash(f'Access request from {professional.full_name} approved and granted.', 'success')
    else:
        new_access = RecordSharing(
            patient_id=current_user.id,
            professional_id=professional.id,
            status='granted'
        )
        db.session.add(new_access)
        db.session.commit()
        flash(f'Access successfully granted to {professional.full_name}.', 'success')

    return redirect(url_for('dashboard'))


@app.route('/access/respond/<int:access_id>/<string:action>', methods=['POST'])
@login_required
def respond_access_request(access_id, action):
    """Allow patients to approve or reject a pending request."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    access = RecordSharing.query.get_or_404(access_id)
    if access.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    professional_name = access.professional.full_name

    if action == 'approve':
        access.status = 'granted'
        db.session.commit()
        flash(f'Access request approved for {professional_name}.', 'success')
    elif action == 'reject':
        db.session.delete(access)
        db.session.commit()
        flash(f'Access request rejected for {professional_name}.', 'info')
    else:
        flash('Invalid action.', 'danger')

    return redirect(url_for('dashboard'))


@app.route('/access/revoke/<int:access_id>', methods=['POST'])
@login_required
def revoke_access(access_id):
    """Allow patients to revoke an active access permission."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    access = RecordSharing.query.get_or_404(access_id)
    if access.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    professional_name = access.professional.full_name
    db.session.delete(access)
    db.session.commit()
    flash(f'Access revoked for {professional_name}.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/shared/<token>')
def view_shared_records(token):
    """Public view of shared patient records via temporary link."""
    link = SharedLink.query.filter_by(token=token).first_or_404()

    # Check expiry — delete and deny if expired
    if link.is_expired:
        log_access('shared_view_expired', target_type='shared_link', target_id=link.id,
                   patient_id=link.patient_id, extra={'token_prefix': token[:8]})
        db.session.delete(link)
        db.session.commit()
        return render_template('shared_expired.html'), 403

    patient = Patient.query.get(link.patient_id)
    profile = patient
    records = MedicalRecord.query.filter_by(patient_id=patient.id, laboratory_id=None).order_by(MedicalRecord.upload_date.desc()).all()
    doctor_notes = DoctorNote.query.filter_by(patient_id=patient.id).order_by(DoctorNote.created_at.desc()).all()
    lab_reports = MedicalRecord.query.filter(MedicalRecord.patient_id == patient.id, MedicalRecord.laboratory_id.isnot(None)).order_by(MedicalRecord.upload_date.desc()).all()

    health_summary = build_health_summary(patient.id)

    log_access('shared_view', target_type='shared_link', target_id=link.id,
               patient_id=patient.id, extra={'token_prefix': token[:8]})

    return render_template('shared_view.html',
                           patient=patient, profile=profile,
                           records=records, doctor_notes=doctor_notes,
                           lab_reports=lab_reports, summary=health_summary,
                           link=link)


@app.route('/shared/<token>/file/<filename>')
def serve_shared_upload(token, filename):
    """Serve uploaded files via shared link."""
    link = SharedLink.query.filter_by(token=token).first_or_404()

    if link.is_expired:
        log_access('shared_download_expired', target_type='shared_link', target_id=link.id,
                   patient_id=link.patient_id, extra={'token_prefix': token[:8]})
        db.session.delete(link)
        db.session.commit()
        abort(403)

    # Verify the file belongs to this patient
    record = MedicalRecord.query.filter_by(file_path=filename, patient_id=link.patient_id).first()
    if not record:
        abort(404)

    log_access('shared_download', target_type='medical_record', target_id=record.id,
               patient_id=link.patient_id, extra={'token_prefix': token[:8]})

    # Serving file securely with fallback to the local project folder
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    if not os.path.exists(file_path):
        proj_uploads = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
        if os.path.exists(os.path.join(proj_uploads, filename)):
            return send_from_directory(proj_uploads, filename)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


# ---------------------------------------------------------------------------
# Routes — Patient Health Vault
# ---------------------------------------------------------------------------
@app.route('/health-vault')
@login_required
def health_vault():
    """Display the patient's health vault with search and filter capabilities."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    # Get query parameters
    search_query = request.args.get('search', '').strip()
    category_filter = request.args.get('category', '').strip()

    # Build query
    query = MedicalRecord.query.filter_by(patient_id=current_user.id, laboratory_id=None)

    if search_query:
        query = query.filter(
            db.or_(
                MedicalRecord.title.ilike(f'%{search_query}%'),
                MedicalRecord.description.ilike(f'%{search_query}%')
            )
        )

    if category_filter and category_filter in HEALTH_RECORD_CATEGORIES:
        query = query.filter_by(category=category_filter)

    records = query.order_by(MedicalRecord.upload_date.desc()).all()
    total_records = MedicalRecord.query.filter_by(patient_id=current_user.id, laboratory_id=None).count()

    return render_template('health_vault.html',
                           records=records,
                           categories=HEALTH_RECORD_CATEGORIES,
                           search_query=search_query,
                           category_filter=category_filter,
                           total_records=total_records)


@app.route('/health-vault/upload', methods=['GET', 'POST'])
@login_required
def upload_record():
    """Upload a new health record."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        category = request.form.get('category', '').strip()
        description = request.form.get('description', '').strip()
        file = request.files.get('file')

        # Validation
        if not title:
            flash('Title is required.', 'danger')
            return redirect(url_for('upload_record'))

        if not category or category not in HEALTH_RECORD_CATEGORIES:
            flash('Please select a valid category.', 'danger')
            return redirect(url_for('upload_record'))

        if not file or file.filename == '':
            flash('Please select a file to upload.', 'danger')
            return redirect(url_for('upload_record'))

        if not allowed_file(file.filename):
            flash('Invalid file type. Only PDF, JPG, and PNG files are allowed.', 'danger')
            return redirect(url_for('upload_record'))

        # Save file with unique name
        original_filename = secure_filename(file.filename)
        unique_filename = generate_unique_filename(original_filename)
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(file_path)

        # Create database record
        record = MedicalRecord(
            patient_id=current_user.id,
            title=title,
            category=category,
            description=description,
            file_path=unique_filename
        )
        db.session.add(record)
        db.session.commit()
        invalidate_patient_cache(current_user.id)

        flash('Health record uploaded successfully!', 'success')
        return redirect(url_for('health_vault'))

    return render_template('upload_record.html', categories=HEALTH_RECORD_CATEGORIES)


@app.route('/health-vault/delete/<int:record_id>', methods=['POST'])
@login_required
def delete_record(record_id):
    """Delete a health record."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    record = MedicalRecord.query.get_or_404(record_id)

    # Ensure the patient owns this record
    if record.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('health_vault'))

    # Delete the file from disk
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], record.file_path)
    if os.path.exists(file_path):
        os.remove(file_path)

    # Delete the database record
    db.session.delete(record)
    db.session.commit()
    invalidate_patient_cache(record.patient_id)

    flash('Health record deleted successfully.', 'success')
    return redirect(url_for('health_vault'))


@app.route('/health-vault/view/<int:record_id>')
@login_required
def view_record(record_id):
    """View a single health record's details."""
    record = MedicalRecord.query.get_or_404(record_id)

    # Access control: patient owns it, or doctor/lab can view if granted access
    if current_user.role == 'patient' and record.patient_id != current_user.id:
        log_access('view_record_denied', target_type='medical_record', target_id=record_id,
                   patient_id=record.patient_id, extra={'reason': 'not_owner'})
        abort(403)
    elif current_user.role in ('doctor', 'laboratory'):
        access = RecordSharing.query.filter_by(
            patient_id=record.patient_id,
            professional_id=current_user.id,
            status='granted'
        ).first()
        if not access:
            log_access('view_record_denied', target_type='medical_record', target_id=record_id,
                       patient_id=record.patient_id, extra={'reason': 'no_grant'})
            abort(403)
    elif current_user.role not in ('patient', 'doctor', 'laboratory'):
        abort(403)

    log_access('view_record', target_type='medical_record', target_id=record.id,
               patient_id=record.patient_id)
    return render_template('view_record.html', record=record, categories=HEALTH_RECORD_CATEGORIES)


@app.route('/uploads/<filename>')
@login_required
def serve_upload(filename):
    """Serve uploaded files securely (only to authorized users)."""
    # Find the record to verify access
    record = MedicalRecord.query.filter_by(file_path=filename).first_or_404()

    # Access control
    if current_user.role == 'patient' and record.patient_id != current_user.id:
        log_access('download_file_denied', target_type='medical_record', target_id=record.id,
                   patient_id=record.patient_id, extra={'reason': 'not_owner'})
        abort(403)
    elif current_user.role in ('doctor', 'laboratory'):
        access = RecordSharing.query.filter_by(
            patient_id=record.patient_id,
            professional_id=current_user.id,
            status='granted'
        ).first()
        if not access:
            log_access('download_file_denied', target_type='medical_record', target_id=record.id,
                       patient_id=record.patient_id, extra={'reason': 'no_grant'})
            abort(403)

    log_access('download_file', target_type='medical_record', target_id=record.id,
               patient_id=record.patient_id)

    # Serving file securely with fallback to the local project folder
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    if not os.path.exists(file_path):
        proj_uploads = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
        if os.path.exists(os.path.join(proj_uploads, filename)):
            return send_from_directory(proj_uploads, filename)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


# ---------------------------------------------------------------------------
# Routes — Doctor Appointment Scheduler & Blood Test Reminder System
# ---------------------------------------------------------------------------
@app.route('/appointment/book', methods=['POST'])
@login_required
def book_appointment():
    """Allow patients to book appointments with doctors."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    doctor_id = request.form.get('doctor_id', type=int)
    app_date_str = request.form.get('appointment_date')  # Format: YYYY-MM-DD
    app_time_str = request.form.get('appointment_time')  # Format: HH:MM
    reason = request.form.get('reason', '').strip()

    if not doctor_id or not app_date_str or not app_time_str or not reason:
        flash('All appointment details are required.', 'danger')
        return redirect(url_for('dashboard'))

    try:
        dt_str = f"{app_date_str} {app_time_str}"
        appointment_date = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
    except ValueError:
        flash('Invalid date or time format.', 'danger')
        return redirect(url_for('dashboard'))

    # Verify doctor exists
    doctor = Doctor.query.get_or_404(doctor_id)

    appointment = Appointment(
        patient_id=current_user.id,
        doctor_id=doctor.id,
        doctor_name=doctor.full_name,
        appointment_date=appointment_date,
        reason=reason,
        status='Upcoming'
    )
    db.session.add(appointment)
    db.session.commit()

    flash(f'Appointment with Dr. {doctor.full_name} scheduled successfully!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/appointment/edit/<int:app_id>', methods=['POST'])
@login_required
def edit_appointment(app_id):
    """Allow patients to edit an existing appointment."""
    appointment = Appointment.query.get_or_404(app_id)
    if appointment.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    doctor_id = request.form.get('doctor_id', type=int)
    app_date_str = request.form.get('appointment_date')  # Format: YYYY-MM-DD
    app_time_str = request.form.get('appointment_time')  # Format: HH:MM
    reason = request.form.get('reason', '').strip()

    if not doctor_id or not app_date_str or not app_time_str or not reason:
        flash('All appointment details are required.', 'danger')
        return redirect(url_for('dashboard'))

    try:
        dt_str = f"{app_date_str} {app_time_str}"
        appointment_date = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
    except ValueError:
        flash('Invalid date or time format.', 'danger')
        return redirect(url_for('dashboard'))

    # Verify doctor exists
    doctor = Doctor.query.get_or_404(doctor_id)

    appointment.doctor_id = doctor.id
    appointment.doctor_name = doctor.full_name
    appointment.appointment_date = appointment_date
    appointment.reason = reason
    db.session.commit()

    flash('Appointment updated successfully!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/appointment/cancel/<int:app_id>', methods=['POST'])
@login_required
def cancel_appointment(app_id):
    """Allow patients to cancel scheduled appointments."""
    appointment = Appointment.query.get_or_404(app_id)
    if appointment.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    appointment.status = 'Cancelled'
    db.session.commit()
    flash('Appointment cancelled successfully.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/reminder/schedule', methods=['POST'])
@login_required
def schedule_reminder():
    """Allow patients to schedule a future blood test date."""
    if current_user.role != 'patient':
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    test_name = request.form.get('test_name', '').strip()
    date_str = request.form.get('scheduled_date')

    if not test_name or not date_str:
        flash('Test name and scheduled date are required.', 'danger')
        return redirect(url_for('dashboard'))

    try:
        scheduled_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        flash('Invalid date format.', 'danger')
        return redirect(url_for('dashboard'))

    reminder = BloodTestReminder(
        patient_id=current_user.id,
        test_name=test_name,
        scheduled_date=scheduled_date
    )
    db.session.add(reminder)
    db.session.commit()

    flash('Blood test reminder scheduled successfully!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/reminder/edit/<int:rem_id>', methods=['POST'])
@login_required
def edit_reminder(rem_id):
    """Allow patients to edit an existing blood test reminder."""
    reminder = BloodTestReminder.query.get_or_404(rem_id)
    if reminder.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    test_name = request.form.get('test_name', '').strip()
    date_str = request.form.get('scheduled_date')

    if not test_name or not date_str:
        flash('Test name and scheduled date are required.', 'danger')
        return redirect(url_for('dashboard'))

    try:
        scheduled_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        flash('Invalid date format.', 'danger')
        return redirect(url_for('dashboard'))

    reminder.test_name = test_name
    reminder.scheduled_date = scheduled_date
    db.session.commit()

    flash('Blood test reminder updated successfully!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/reminder/delete/<int:rem_id>', methods=['POST'])
@login_required
def delete_reminder(rem_id):
    """Allow patients to delete a blood test reminder."""
    reminder = BloodTestReminder.query.get_or_404(rem_id)
    if reminder.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    db.session.delete(reminder)
    db.session.commit()

    flash('Blood test reminder deleted successfully.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/reminder/complete/<int:rem_id>', methods=['POST'])
@login_required
def complete_reminder(rem_id):
    """Mark a blood test reminder as completed."""
    reminder = BloodTestReminder.query.get_or_404(rem_id)
    if reminder.patient_id != current_user.id:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    reminder.completed = True
    db.session.commit()
    flash('Blood test reminder marked as completed.', 'success')
    return redirect(url_for('dashboard'))


# ---------------------------------------------------------------------------
# Error Handler for File Too Large
# ---------------------------------------------------------------------------
@app.errorhandler(413)
def file_too_large(e):
    flash('File is too large. Maximum file size is 16 MB.', 'danger')
    return redirect(url_for('upload_record'))


# ---------------------------------------------------------------------------
# Error handlers — themed pages for 403 / 404 / 500
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def handle_403(e):
    log_access('error_403', extra={'reason': str(e)[:200]})
    return render_template('errors/403.html'), 403


@app.errorhandler(404)
def handle_404(e):
    log_access('error_404')
    return render_template('errors/404.html'), 404


@app.errorhandler(500)
def handle_500(e):
    log_access('error_500', extra={'error': str(e)[:500]})
    app.logger.exception('Unhandled 500')
    return render_template('errors/500.html'), 500


# ---------------------------------------------------------------------------
# Database Initialization & Run
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        print(' * Database initialized successfully.')
        print(f' * Upload folder: {UPLOAD_FOLDER}')
    port = int(os.environ.get('PORT', 5000))
    # Production deployments should use a real WSGI server (e.g. gunicorn).
    # This block is the local dev entrypoint only.
    app.run(debug=not IS_PRODUCTION, host='0.0.0.0', port=port)
