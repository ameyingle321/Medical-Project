"""Password validation and rate-limit helpers."""
import re
from flask import flash, redirect, url_for, request
from flask_login import current_user
from models import User


def validate_password_strength(password):
    """Enforce server-side password policy.

    Returns (ok: bool, message: str | None). Length cap prevents DoS via
    massive password hashing.
    """
    if not password or len(password) < 12:
        return False, 'Password must be at least 12 characters.'
    if len(password) > 128:
        return False, 'Password must be 128 characters or fewer.'
    # Require at least one of each: lower, upper, digit, special
    if not re.search(r'[a-z]', password):
        return False, 'Password must contain a lowercase letter.'
    if not re.search(r'[A-Z]', password):
        return False, 'Password must contain an uppercase letter.'
    if not re.search(r'\d', password):
        return False, 'Password must contain a digit.'
    if not re.search(r'[^A-Za-z0-9]', password):
        return False, 'Password must contain a special character.'
    return True, None


def get_real_user_or_dummy_password_hash(password):
    """Return ``(user, is_dummy_run)`` so login handler can equalize timing.

    When no user matches the supplied email, run PBKDF2 against a stored
    dummy hash so an attacker cannot tell "unknown email" from "wrong
    password" via response time.
    """
    # A real Werkzeug-formatted dummy hash; format must match what
    # generate_password_hash produces so check_password_hash runs the
    # full algorithm.
    dummy_hash = (
        "pbkdf2:sha256:600000$abcdefghijklmnop$"
        "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    )
    user = User.query.filter_by(email=request.form.get('email', '').strip()).first()
    if user is None:
        return None, dummy_hash
    return user, user.password