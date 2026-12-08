"""V38: explicit HTTP Basic authorization for a localhost thesis deployment.

This module does not claim to identify the physical operator or verify evidence.
Always put TLS/HTTPS in front of this service before any remote use.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

_ITERATIONS = 310_000
_MAX_AUTH_HEADER = 2048
_READ_ONLY_POST_PREFIXES = (
    '/api/ml-showcase/batches/',
    '/api/ml-experiments/',
    '/api/headcount-predictions/',
    '/api/enrichment-ml/batches/',
)
_READ_ONLY_POST_SUFFIXES = ('/predict', '/compare')


@dataclass(frozen=True)
class Identity:
    username: str
    role: str


def hash_password(password: str, salt: bytes | None = None) -> str:
    if len(password) < 12:
        raise ValueError('Пароль должен содержать не менее 12 символов.')
    salt = salt if salt is not None else secrets.token_bytes(16)
    if len(salt) < 16:
        raise ValueError('Недостаточная длина соли.')
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, _ITERATIONS)
    return f'pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}'


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, count, salt, expected = encoded.split('$', 3)
        if algo != 'pbkdf2_sha256' or int(count) < _ITERATIONS:
            return False
        iterations = int(count)
        if iterations > 1_000_000:
            return False
        salt_b = bytes.fromhex(salt)
        expected_b = bytes.fromhex(expected)
        if len(salt_b) < 16 or len(expected_b) != 32:
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt_b, iterations)
        return hmac.compare_digest(actual, expected_b)
    except (ValueError, TypeError, OverflowError):
        return False


def enabled() -> bool:
    return os.getenv('AUTH_ENABLED', '').strip().lower() in {'1', 'true', 'yes'}


def validate_configuration() -> None:
    if not enabled():
        return
    admin_name = os.getenv('AUTH_ADMIN_USER', 'admin')
    analyst_name = os.getenv('AUTH_ANALYST_USER', 'analyst')
    if not admin_name or not analyst_name or admin_name == analyst_name:
        raise RuntimeError('Укажи разные имена администратора и аналитика.')
    for key in ('AUTH_ADMIN_HASH', 'AUTH_ANALYST_HASH'):
        value = os.getenv(key, '')
        if not value.startswith('pbkdf2_sha256$'):
            raise RuntimeError(f'Защита включена, но {key} не настроен.')
        if not verify_password('configuration_probe_password', value):
            # A valid hash is distinct from the check password; verify parser without
            # requiring a known password by checking its encoded structure.
            try:
                a, rounds, salt, digest = value.split('$')
                assert a == 'pbkdf2_sha256'
                assert _ITERATIONS <= int(rounds) <= 1_000_000
                assert len(bytes.fromhex(salt)) >= 16
                assert len(bytes.fromhex(digest)) == 32
            except (ValueError, AssertionError) as exc:
                raise RuntimeError(f'Некорректный формат {key}.') from exc


def parse_identity(header: str | None) -> Identity | None:
    if not header or len(header) > _MAX_AUTH_HEADER:
        return None
    kind, sep, token = header.partition(' ')
    if not sep or kind.lower() != 'basic':
        return None
    try:
        decoded = base64.b64decode(token, validate=True).decode('utf-8')
        username, password = decoded.split(':', 1)
    except (UnicodeError, ValueError, binascii.Error):
        return None
    for role in ('admin', 'analyst'):
        account = os.getenv(f'AUTH_{role.upper()}_USER', role)
        digest = os.getenv(f'AUTH_{role.upper()}_HASH', '')
        # Do not evaluate a hash for an unknown account.
        if hmac.compare_digest(username, account) and verify_password(password, digest):
            return Identity(username=username, role=role)
    return None


def permitted(identity: Identity, method: str, path: str) -> bool:
    if path.startswith('/api/operator-audit/'):
        return identity.role == 'admin'
    if identity.role == 'admin':
        return True
    if method.upper() in {'GET', 'HEAD', 'OPTIONS'}:
        return True
    # Only computation endpoints explicitly classified as read-only are allowed.
    return (method.upper() == 'POST' and
            any(path.startswith(p) for p in _READ_ONLY_POST_PREFIXES) and
            path.endswith(_READ_ONLY_POST_SUFFIXES))


def identity_is_readonly_calculation(identity: Identity, method: str, path: str) -> bool:
    return (method.upper() == 'POST' and
            any(path.startswith(p) for p in _READ_ONLY_POST_PREFIXES) and
            path.endswith(_READ_ONLY_POST_SUFFIXES))


def install_security(app: FastAPI) -> None:
    validate_configuration()

    @app.middleware('http')
    async def auth_guard(request: Request, call_next):
        path = request.url.path
        protected = path.startswith('/api/') or path in {'/docs', '/redoc', '/openapi.json'}
        if not protected or not enabled():
            return await call_next(request)
        user = parse_identity(request.headers.get('authorization'))
        if user is None:
            return JSONResponse({'detail': 'Требуется авторизация.'}, status_code=401,
                                headers={'Cache-Control': 'no-store'})
        if not permitted(user, request.method, path):
            return JSONResponse({'detail': 'Недостаточно прав для этого действия.'},
                                status_code=403, headers={'Cache-Control': 'no-store'})
        request.state.auth_identity = user
        # V39. Audit every authenticated mutation before permitting its execution.
        # Read-only calculations remain out of the operator-change log.
        is_mutation = request.method.upper() not in {'GET', 'HEAD', 'OPTIONS'} and not (
            identity_is_readonly_calculation(user, request.method, path))
        audit_id = None
        if is_mutation and os.getenv('ACTION_AUDIT_ENABLED', '').lower() in {'1','true','yes'}:
            from security import action_audit_v39
            try:
                audit_id = action_audit_v39.start_action(
                    username=user.username, role=user.role,
                    method=request.method.upper(), path=path)
            except Exception:
                return JSONResponse({'detail': 'Журнал действий недоступен. Запись отменена.'},
                                    status_code=503, headers={'Cache-Control': 'no-store'})
        try:
            response = await call_next(request)
        except Exception:
            if audit_id is not None:
                try:
                    action_audit_v39.finish_action(audit_id, 500)
                except Exception:
                    pass
            raise
        if audit_id is not None:
            try:
                action_audit_v39.finish_action(audit_id, response.status_code)
            except Exception:
                # STARTED remains visible and must be investigated manually.
                pass
        response.headers['Cache-Control'] = 'no-store'
        return response
