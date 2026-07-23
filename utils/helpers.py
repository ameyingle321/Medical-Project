"""Helper functions used by HealthVault routes.

Extracted from ``app.py`` during the Phase 2 refactor. Behavior is
unchanged — only the location moved.

Phase 4 — Cached aggregations
-----------------------------
``build_health_summary`` and ``build_checkup_alerts`` wrap multiple DB
queries whose results change at most once per record write, so we cache
them with a short TTL. The cache key is bucketed to the current day so a
patient never sees stale data past midnight, and is invalidated on every
record/note write via ``invalidate_patient_cache(patient_id)``.
"""
from datetime import date


def _today_key():
    """Return a day-bucketed key segment so cache stays fresh each midnight."""
    return date.today().isoformat()


def invalidate_patient_cache(patient_id):
    """Drop any cached aggregates for this patient. Call after record /
    note / appointment writes so a returning user sees the change immediately.
    """
    try:
        cache.delete_memoized(_cached_summary, patient_id, _today_key())
        cache.delete_memoized(_cached_alerts, patient_id, _today_key())
    except Exception:
        pass
import io
import os
import uuid
import json
import base64
from datetime import datetime, timedelta, timezone
from flask import url_for
from models import (
    MedicalRecord, DoctorNote, Appointment, BloodTestReminder,
    HEALTH_RECORD_CATEGORIES, cache,
)


# ---------------------------------------------------------------------------
# File upload utilities
# ---------------------------------------------------------------------------
ALLOWED_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png'}
ALLOWED_MIME_TYPES = {'application/pdf', 'image/jpeg', 'image/png'}


def allowed_file(filename):
    """Check if the file extension is in the allow-list."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def generate_unique_filename(filename):
    """Generate a unique filename to prevent overwrites.

    Output has no relationship to user input, so even if the input were
    path-traversal-attempted the on-disk filename is safe.
    """
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else 'bin'
    return f"{uuid.uuid4().hex}.{ext}"


def validate_upload_mime(file_storage):
    """Sniff the first bytes of an upload and confirm MIME matches an allowed
    type. Returns (ok, mime). Caller must ``seek(0)`` afterward if writing.

    Requires the optional ``python-magic`` / ``python-magic-bin`` package.
    If unavailable, falls back to True so dev works without the dep.
    """
    try:
        import magic  # provided by python-magic or python-magic-bin
    except ImportError:
        return True, None  # graceful fallback when magic is not installed
    head = file_storage.stream.read(2048)
    file_storage.stream.seek(0)
    detected = magic.from_buffer(head, mime=True)
    return detected in ALLOWED_MIME_TYPES, detected


# ---------------------------------------------------------------------------
# Aggregations for the patient dashboard / summary pages
# ---------------------------------------------------------------------------
def build_health_timeline(patient_id):
    """Build a unified chronological timeline of all patient health events."""
    timeline = []

    # Health records (excluding Prescriptions, where laboratory_id is None)
    records = MedicalRecord.query.options(
        _selectinload_lab()
    ).filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.category != 'Prescription',
        MedicalRecord.laboratory_id.is_(None)
    ).all()
    for r in records:
        timeline.append({
            'type': 'record',
            'icon': 'bi-archive-fill',
            'color': 'teal',
            'title': r.title,
            'subtitle': r.category,
            'description': r.description or '',
            'date': r.upload_date,
            'link': url_for('view_record', record_id=r.id),
        })

    # Prescriptions
    prescriptions = MedicalRecord.query.filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.category == 'Prescription',
        MedicalRecord.laboratory_id.is_(None)
    ).all()
    for p in prescriptions:
        timeline.append({
            'type': 'prescription',
            'icon': 'bi-capsule',
            'color': 'green',
            'title': p.title,
            'subtitle': 'Prescription',
            'description': p.description or '',
            'date': p.upload_date,
            'link': url_for('view_record', record_id=p.id),
        })

    # Doctor notes — eager-load doctor relationship to avoid N+1
    from sqlalchemy.orm import joinedload
    notes = DoctorNote.query.options(
        joinedload(DoctorNote.doctor)
    ).filter_by(patient_id=patient_id).all()
    for n in notes:
        parts = []
        if n.diagnosis:
            parts.append(f"Diagnosis: {n.diagnosis[:100]}")
        if n.treatment:
            parts.append(f"Treatment: {n.treatment[:100]}")
        if n.prescription:
            parts.append(f"Rx: {n.prescription[:100]}")
        timeline.append({
            'type': 'doctor_note',
            'icon': 'bi-clipboard2-pulse-fill',
            'color': 'blue',
            'title': f"Clinical Note by Dr. {n.doctor.full_name}",
            'subtitle': 'Doctor Visit',
            'description': ' | '.join(parts) if parts else 'No details',
            'date': n.created_at,
            'link': url_for('view_patient', patient_id=patient_id) + '#doctor-notes',
        })

    # Lab reports — eager-load laboratory relationship
    lab_reports = MedicalRecord.query.options(
        _selectinload_lab()
    ).filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.laboratory_id.isnot(None)
    ).all()
    for lr in lab_reports:
        timeline.append({
            'type': 'lab_report',
            'icon': 'bi-flask',
            'color': 'pink',
            'title': f"{lr.report_type} Report",
            'subtitle': f"Lab: {lr.lab.full_name if lr.lab else 'Laboratory'}",
            'description': lr.description or '',
            'date': lr.uploaded_at,
            'link': url_for('serve_upload', filename=lr.report_file),
        })

    # Appointments — eager-load doctor relationship
    appointments = Appointment.query.options(
        joinedload(Appointment.doctor)
    ).filter_by(patient_id=patient_id).all()
    for a in appointments:
        timeline.append({
            'type': 'appointment',
            'icon': 'bi-calendar-event-fill',
            'color': 'purple',
            'title': f"Appointment with Dr. {a.doctor_name or a.doctor.full_name}",
            'subtitle': f"Reason: {a.reason}",
            'description': f"Status: {a.status}",
            'date': a.appointment_date,
            'link': url_for('dashboard'),
        })

    # Blood test reminders
    reminders = BloodTestReminder.query.filter_by(patient_id=patient_id).all()
    for rem in reminders:
        rem_datetime = datetime.combine(rem.scheduled_date, datetime.min.time())
        timeline.append({
            'type': 'reminder',
            'icon': 'bi-droplet-fill',
            'color': 'danger',
            'title': f"Blood Test Scheduled: {rem.test_name}",
            'subtitle': f"Reminder ({rem.status})",
            'description': f"Status: {rem.status} | Scheduled Date: {rem.scheduled_date.strftime('%B %d, %Y')}",
            'date': rem_datetime,
            'link': url_for('dashboard'),
        })

    timeline.sort(key=lambda x: x['date'], reverse=True)
    return timeline


def _selectinload_lab():
    """Lazy helper so eager-loading imports stay in one place."""
    from sqlalchemy.orm import selectinload
    return selectinload(MedicalRecord.laboratory)


@cache.memoize(timeout=60)
def _cached_summary(patient_id, _day=None):
    """Memoizable inner function — Flask-Caching hashes args into the key."""
    # Imported lazily so the module loads without requiring app context.
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)

    health_records_count = MedicalRecord.query.filter_by(patient_id=patient_id, laboratory_id=None).count()
    lab_reports_count = MedicalRecord.query.filter(MedicalRecord.patient_id == patient_id, MedicalRecord.laboratory_id.isnot(None)).count()
    total_reports = health_records_count + lab_reports_count

    latest_prescription = MedicalRecord.query.filter_by(
        patient_id=patient_id, category='Prescription'
    ).order_by(MedicalRecord.upload_date.desc()).first()
    latest_prescription_date = latest_prescription.upload_date if latest_prescription else None

    latest_rx_note = DoctorNote.query.filter(
        DoctorNote.patient_id == patient_id,
        DoctorNote.prescription.isnot(None),
        DoctorNote.prescription != ''
    ).order_by(DoctorNote.created_at.desc()).first()

    if latest_rx_note:
        if not latest_prescription_date or latest_rx_note.created_at > latest_prescription_date:
            latest_prescription_date = latest_rx_note.created_at

    latest_lab = MedicalRecord.query.filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.laboratory_id.isnot(None)
    ).order_by(MedicalRecord.upload_date.desc()).first()
    latest_lab_date = latest_lab.upload_date if latest_lab else None
    latest_lab_type = latest_lab.category if latest_lab else None

    current_medications = latest_rx_note.prescription if latest_rx_note else None

    last_doctor_visit = DoctorNote.query.filter_by(patient_id=patient_id).order_by(
        DoctorNote.created_at.desc()
    ).first()
    last_visit_date = last_doctor_visit.created_at if last_doctor_visit else None
    last_visit_doctor = last_doctor_visit.doctor.full_name if last_doctor_visit else None

    return {
        'total_reports': total_reports,
        'latest_prescription_date': latest_prescription_date,
        'latest_lab_date': latest_lab_date,
        'latest_lab_type': latest_lab_type,
        'current_medications': current_medications,
        'last_visit_date': last_visit_date,
        'last_visit_doctor': last_visit_doctor,
    }


def build_health_summary(patient_id):
    """Public entry point. Pulls from cache when possible, otherwise delegates
    to the memoizable inner function. Cache key is bucketed by day so the
    result refreshes each midnight.
    """
    return _cached_summary(patient_id, _today_key())


def build_checkup_alerts(patient_id):
    """Public entry point. Cached with a 60s TTL, keyed per patient per day.
    """
    return _cached_alerts(patient_id, _today_key())


@cache.memoize(timeout=60)
def _cached_alerts(patient_id, _day=None):
    """Memoizable inner function for checkup alerts."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    alerts = []

    twelve_months_ago = now - timedelta(days=365)
    latest_blood_test_record = MedicalRecord.query.filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.category == 'Blood Test',
        MedicalRecord.laboratory_id.is_(None),
        MedicalRecord.upload_date >= twelve_months_ago
    ).first()
    latest_blood_test_lab = MedicalRecord.query.filter(
        MedicalRecord.patient_id == patient_id,
        MedicalRecord.category == 'Blood Test',
        MedicalRecord.laboratory_id.isnot(None),
        MedicalRecord.upload_date >= twelve_months_ago
    ).first()

    if not latest_blood_test_record and not latest_blood_test_lab:
        alerts.append({
            'type': 'blood_test',
            'icon': 'bi-droplet-fill',
            'color': '#f87171',
            'bg': 'rgba(239, 68, 68, 0.12)',
            'title': 'Blood Test Overdue',
            'message': 'Routine blood test recommended.',
            'detail': 'No blood test record found in the last 12 months. Regular blood work helps detect health issues early.',
        })

    six_months_ago = now - timedelta(days=180)
    latest_doctor_visit = DoctorNote.query.filter(
        DoctorNote.patient_id == patient_id,
        DoctorNote.created_at >= six_months_ago
    ).first()

    if not latest_doctor_visit:
        alerts.append({
            'type': 'doctor_visit',
            'icon': 'bi-clipboard2-pulse-fill',
            'color': '#fbbf24',
            'bg': 'rgba(251, 191, 36, 0.12)',
            'title': 'Doctor Visit Overdue',
            'message': 'Doctor consultation recommended.',
            'detail': 'No doctor visit recorded in the last 6 months. Regular checkups help maintain your overall health.',
        })

    return alerts


def generate_qr_code_base64(data_dict):
    """Generate a QR code from a dictionary and return as base64 string."""
    import qrcode

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(json.dumps(data_dict, ensure_ascii=False))
    qr.make(fit=True)

    img = qr.make_image(fill_color="#0b1120", back_color="#ffffff")

    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)
    return base64.b64encode(buffer.getvalue()).decode('utf-8')