from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, timedelta, timezone


def _now_utc():
    """Timezone-naive UTC timestamp (`now()`) for SQLAlchemy column defaults.

    Consistent with SQLite string storage and Jinja comparisons.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ensure_naive_utc(dt):
    """Ensure datetime is naive UTC for comparison with `_now_utc()`."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


from flask_caching import Cache

db = SQLAlchemy()
cache = Cache()

HEALTH_RECORD_CATEGORIES = [
    'Prescription',
    'Blood Test',
    'X-Ray',
    'MRI',
    'CT Scan',
    'Ultrasound',
    'Vaccination',
    'Discharge Summary',
    'Other'
]


class User(UserMixin, db.Model):
    """User model for authentication and role management."""
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # 'patient', 'doctor', 'laboratory'
    created_at = db.Column(db.DateTime, default=_now_utc)

    # Phase 3 — account lockout for brute-force protection
    failed_login_attempts = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime, nullable=True)

    __mapper_args__ = {
        'polymorphic_on': role,
        'polymorphic_identity': 'user'
    }

    @property
    def is_locked(self):
        return self.locked_until is not None and _ensure_naive_utc(self.locked_until) > _now_utc()

    def __repr__(self):
        return f'<User {self.email} ({self.role})>'


class Patient(User):
    """Patient entity containing medical profile details."""
    __tablename__ = 'patients'
    id = db.Column(db.Integer, db.ForeignKey('users.id'), primary_key=True)
    
    # Profile fields (previously in PatientProfile)
    age = db.Column(db.Integer, nullable=True)
    gender = db.Column(db.String(20), nullable=True)
    blood_group = db.Column(db.String(10), nullable=True)
    emergency_contact = db.Column(db.String(20), nullable=True)
    mobile_number = db.Column(db.String(20), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    allergies = db.Column(db.Text, nullable=True)
    chronic_condition = db.Column(db.String(100), nullable=True)
    updated_at = db.Column(db.DateTime, default=_now_utc, onupdate=_now_utc)
    
    # One Doctor can manage many Patients
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=True, index=True)

    # Relationships
    doctor = db.relationship('Doctor', back_populates='patients', foreign_keys=[doctor_id])
    medical_records = db.relationship('MedicalRecord', back_populates='patient', cascade='all, delete-orphan', lazy=True)
    doctor_notes = db.relationship('DoctorNote', back_populates='patient', foreign_keys='DoctorNote.patient_id', cascade='all, delete-orphan', lazy=True)
    shared_records = db.relationship('RecordSharing', back_populates='patient', cascade='all, delete-orphan', lazy=True)

    __mapper_args__ = {
        'polymorphic_identity': 'patient'
    }

    @property
    def patient_profile(self):
        """Compatibility property for templates accessing user.patient_profile."""
        return self

    def __repr__(self):
        return f'<Patient {self.email}>'


class Doctor(User):
    """Doctor entity containing clinical details."""
    __tablename__ = 'doctors'
    id = db.Column(db.Integer, db.ForeignKey('users.id'), primary_key=True)
    specialization = db.Column(db.String(100), default='General Medicine')
    hospital_name = db.Column(db.String(200), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    experience = db.Column(db.Integer, nullable=True)

    # Relationships
    patients = db.relationship('Patient', back_populates='doctor', foreign_keys='Patient.doctor_id', lazy=True)
    doctor_notes = db.relationship('DoctorNote', back_populates='doctor', foreign_keys='DoctorNote.doctor_id', cascade='all, delete-orphan', lazy=True)
    shared_records = db.relationship('RecordSharing', back_populates='doctor', foreign_keys='RecordSharing.professional_id', cascade='all, delete-orphan', lazy=True, overlaps="professional")

    __mapper_args__ = {
        'polymorphic_identity': 'doctor'
    }

    def __repr__(self):
        return f'<Doctor {self.email}>'


class Laboratory(User):
    """Laboratory entity containing facility details."""
    __tablename__ = 'laboratories'
    id = db.Column(db.Integer, db.ForeignKey('users.id'), primary_key=True)
    location = db.Column(db.String(200), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    accreditation_status = db.Column(db.String(100), nullable=True)

    # Relationships
    medical_records = db.relationship('MedicalRecord', back_populates='laboratory', lazy=True)

    __mapper_args__ = {
        'polymorphic_identity': 'laboratory'
    }

    def __repr__(self):
        return f'<Laboratory {self.email}>'


class MedicalRecord(db.Model):
    """Unified medical records (prescriptions, test results, and laboratory uploads)."""
    __tablename__ = 'medical_records'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    laboratory_id = db.Column(db.Integer, db.ForeignKey('laboratories.id'), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(50), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    file_path = db.Column(db.String(500), nullable=False, unique=True)
    upload_date = db.Column(db.DateTime, default=_now_utc, index=True)

    # Relationships
    patient = db.relationship('Patient', back_populates='medical_records', foreign_keys=[patient_id])
    laboratory = db.relationship('Laboratory', back_populates='medical_records', foreign_keys=[laboratory_id])

    @property
    def report_type(self):
        """Compatibility property for templates expecting LabReport.report_type."""
        return self.category

    @property
    def report_file(self):
        """Compatibility property for templates expecting LabReport.report_file."""
        return self.file_path

    @property
    def uploaded_at(self):
        """Compatibility property for templates expecting LabReport.uploaded_at."""
        return self.upload_date

    @property
    def lab(self):
        """Compatibility property for templates expecting LabReport.lab."""
        return self.laboratory

    def __repr__(self):
        return f'<MedicalRecord {self.title} (patient_id={self.patient_id})>'


class DoctorNote(db.Model):
    """Clinical notes, diagnosis, and treatment plans added by doctors."""
    __tablename__ = 'doctor_notes'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False, index=True)
    diagnosis = db.Column(db.Text, nullable=True)
    treatment = db.Column(db.Text, nullable=True)
    prescription = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=_now_utc)

    # Relationships
    patient = db.relationship('Patient', back_populates='doctor_notes', foreign_keys=[patient_id])
    doctor = db.relationship('Doctor', back_populates='doctor_notes', foreign_keys=[doctor_id])

    def __repr__(self):
        return f'<DoctorNote patient={self.patient_id} doctor={self.doctor_id}>'


class RecordSharing(db.Model):
    """Access permissions and sharing controls between patients and doctors/laboratories."""
    __tablename__ = 'record_sharings'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    professional_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    status = db.Column(db.String(20), default='pending', index=True)  # 'pending', 'granted'
    created_at = db.Column(db.DateTime, default=_now_utc)
    updated_at = db.Column(db.DateTime, default=_now_utc, onupdate=_now_utc)

    # Relationships
    patient = db.relationship('Patient', foreign_keys=[patient_id], back_populates='shared_records', overlaps="given_accesses")
    professional = db.relationship('User', foreign_keys=[professional_id], overlaps="shared_records,doctor")
    
    # Specific link to Doctor
    doctor = db.relationship('Doctor', foreign_keys=[professional_id], primaryjoin='RecordSharing.professional_id == Doctor.id', viewonly=True, overlaps="professional,shared_records")

    __table_args__ = (
        db.UniqueConstraint('patient_id', 'professional_id', name='unique_patient_professional_sharing'),
    )

    def __repr__(self):
        return f'<RecordSharing patient={self.patient_id} professional={self.professional_id} status={self.status}>'


class SharedLink(db.Model):
    """Temporary secure sharing links for patient records."""
    __tablename__ = 'shared_links'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    token = db.Column(db.String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=_now_utc)

    patient = db.relationship('Patient', backref='shared_links')

    @property
    def is_expired(self):
        """Check if the sharing link has expired."""
        return _now_utc() > _ensure_naive_utc(self.expires_at)

    @property
    def hours_remaining(self):
        """Return remaining hours as a float."""
        exp = _ensure_naive_utc(self.expires_at)
        if not exp:
            return 0.0
        return round((exp - _now_utc()).total_seconds() / 3600, 1)

    def __repr__(self):
        return f'<SharedLink patient={self.patient_id} expires={self.expires_at}>'


class Appointment(db.Model):
    """Appointments scheduled between patients and doctors."""
    __tablename__ = 'appointments'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False, index=True)
    doctor_name = db.Column(db.String(150), nullable=True)
    appointment_date = db.Column(db.DateTime, nullable=False, index=True)
    reason = db.Column(db.String(250), nullable=False)
    status = db.Column(db.String(20), default='Upcoming')  # 'Upcoming', 'Completed', 'Cancelled'
    created_at = db.Column(db.DateTime, default=_now_utc)

    # Relationships
    patient = db.relationship('Patient', backref=db.backref('appointments', cascade='all, delete-orphan', lazy=True))
    doctor = db.relationship('Doctor', backref=db.backref('appointments', cascade='all, delete-orphan', lazy=True))

    @property
    def date(self):
        """Extract date component."""
        return self.appointment_date.date()

    @property
    def time(self):
        """Extract time component."""
        return self.appointment_date.time()

    def __repr__(self):
        return f'<Appointment patient={self.patient_id} doctor={self.doctor_id} date={self.appointment_date} status={self.status}>'


class BloodTestReminder(db.Model):
    """Reminders scheduled by patients for their upcoming blood tests."""
    __tablename__ = 'blood_test_reminders'

    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    test_name = db.Column(db.String(150), nullable=False)
    scheduled_date = db.Column(db.Date, nullable=False, index=True)
    completed = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=_now_utc)

    # Relationships
    patient = db.relationship('Patient', backref=db.backref('blood_test_reminders', cascade='all, delete-orphan', lazy=True))

    @property
    def status(self):
        """Dynamic status: Overdue, Due Soon, or Upcoming."""
        if self.completed:
            return 'Completed'
        today = datetime.now(timezone.utc).date()
        scheduled = self.scheduled_date
        
        # Make sure scheduled is a date object
        if isinstance(scheduled, datetime):
            scheduled = scheduled.date()
            
        if scheduled < today:
            return 'Overdue'
        elif scheduled <= today + timedelta(days=3):
            return 'Due Soon'
        else:
            return 'Upcoming'

    def __repr__(self):
        return f'<BloodTestReminder patient={self.patient_id} date={self.scheduled_date} status={self.status}>'

