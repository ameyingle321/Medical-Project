"""Authorization decorators for HealthVault.

Each decorator composes on top of ``@login_required`` (already applied at
the route) and centralizes the role/ownership checks that were previously
duplicated inline across handlers. All decorators return a Flask redirect
Response on failure, matching the existing ``flash + redirect`` UX.
"""
from functools import wraps
from flask import flash, redirect, url_for, abort
from flask_login import current_user


def patient_required(view):
    """Reject non-patient roles. Use AFTER ``@login_required``."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user.role != 'patient':
            flash('Access denied.', 'danger')
            return redirect(url_for('dashboard'))
        return view(*args, **kwargs)
    return wrapper


def roles_required(*roles):
    """Reject any role not in the allowed tuple."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if current_user.role not in roles:
                flash('Access denied.', 'danger')
                return redirect(url_for('dashboard'))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def patient_must_own(attr='patient_id'):
    """For handlers that fetch a row and need to confirm the caller owns it.

    The decorated view must accept the fetched object as the **first** positional
    argument (after ``self`` for methods) so the decorator can inspect it.
    Alternative: pass ``obj_kw`` if the object comes in as a kwarg.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            obj = kwargs.get('obj') or (args[0] if args else None)
            if obj is None:
                # No object injected; defer to view's own validation
                return view(*args, **kwargs)
            if getattr(obj, attr, None) != current_user.id:
                flash('Access denied.', 'danger')
                return redirect(url_for('dashboard'))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def professional_with_grant(patient_id_resolver):
    """Confirm the current doctor/lab has a granted ``RecordSharing`` for the
    patient being accessed.

    The decorated view must accept ``patient_id`` as a kwarg. We resolve the
    patient id via the supplied callable (handles the case where the view
    receives a record whose ``patient_id`` differs from the URL kwarg).
    """
    from models import RecordSharing  # local import to avoid circular

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if current_user.role not in ('doctor', 'laboratory'):
                flash('Access denied.', 'danger')
                return redirect(url_for('dashboard'))
            pid = patient_id_resolver(kwargs)
            access = RecordSharing.query.filter_by(
                patient_id=pid,
                professional_id=current_user.id,
                status='granted'
            ).first()
            if not access:
                flash('Access denied. You do not have permission to view this patient\'s records.', 'danger')
                return redirect(url_for('dashboard'))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def abort_if_missing_csrf():
    """No-op placeholder. CSRF is enforced globally by Flask-WTF when installed
    (Phase 3). Kept here so call sites can document the intent."""
    return None