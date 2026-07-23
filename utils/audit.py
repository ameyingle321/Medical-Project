"""Audit logging for HIPAA-adjacent access tracking.

Logs every PHI-touching handler invocation to ``logs/audit.log`` as JSON
lines. In production the log file should be mounted on a durable volume
and the file permissions set to append-only (mode 0644 or stricter).

This is intentionally simple: append-only NDJSON with one entry per access.
For a real deployment, ship logs to a SIEM / CloudWatch / Datadog.
"""
import json
import os
import logging
from datetime import datetime, timezone
from flask import request, current_app
from flask_login import current_user

_AUDIT_LOGGER = None


def _get_logger():
    global _AUDIT_LOGGER
    if _AUDIT_LOGGER is None:
        os.makedirs('logs', exist_ok=True)
        logger = logging.getLogger('healthvault.audit')
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            handler = logging.FileHandler('logs/audit.log')
            handler.setFormatter(logging.Formatter('%(message)s'))
            logger.addHandler(handler)
        logger.propagate = False
        _AUDIT_LOGGER = logger
    return _AUDIT_LOGGER


def log_access(action, target_type=None, target_id=None, patient_id=None, extra=None):
    """Append an audit entry. Safe to call without an active request context."""
    try:
        actor_id = current_user.id if current_user.is_authenticated else None
        actor_email = getattr(current_user, 'email', None) if current_user.is_authenticated else None
        actor_role = getattr(current_user, 'role', 'anonymous') if current_user.is_authenticated else 'anonymous'
    except Exception:
        actor_id, actor_email, actor_role = None, None, 'anonymous'

    entry = {
        'ts': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
        'action': action,
        'actor_id': actor_id,
        'actor_email': actor_email,
        'actor_role': actor_role,
        'target_type': target_type,
        'target_id': target_id,
        'patient_id': patient_id,
        'ip': request.remote_addr if request else None,
        'user_agent': (request.user_agent.string[:500] if request and request.user_agent else None),
        'extra': extra,
    }
    try:
        _get_logger().info(json.dumps(entry, default=str))
    except Exception as e:
        # Audit logging must never crash the request
        try:
            current_app.logger.warning('audit log write failed: %s', e)
        except Exception:
            pass