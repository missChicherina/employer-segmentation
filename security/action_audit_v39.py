"""V39. Minimal write-action audit. No payloads, query strings or passwords.

Audit STARTED is persisted before an authorized mutation. If this fails, mutation is
blocked. COMPLETED/FAILED is best-effort after the response; STARTED means outcome
is unconfirmed, not that the operation necessarily succeeded.
"""
from __future__ import annotations

import re
from sqlalchemy import text


def normalized_path(path: str) -> str:
    # Never persist raw user-controlled identifiers in URL paths.
    path = path[:256]
    return re.sub(r'(?<=/)[0-9a-fA-F-]{8,}(?=/|$)|(?<=/)\d+(?=/|$)', '{id}', path)


def start_action(*, username: str, role: str, method: str, path: str) -> int:
    from database import engine
    with engine.begin() as conn:
        return int(conn.execute(text('''
            INSERT INTO public.operator_action_audit
                (actor, role, http_method, route, outcome)
            VALUES (:actor,:role,:method,:route,'STARTED')
            RETURNING audit_id
        '''), {'actor': username[:100], 'role': role, 'method': method[:8],
               'route': normalized_path(path)}).scalar_one())


def finish_action(audit_id: int, status: int) -> None:
    from database import engine
    with engine.begin() as conn:
        conn.execute(text('''
            UPDATE public.operator_action_audit
            SET outcome = :outcome, http_status = :status, finished_at = NOW()
            WHERE audit_id = :id AND outcome = 'STARTED'
        '''), {'outcome': 'COMPLETED' if status < 400 else 'FAILED',
               'status': status, 'id': audit_id})


def recent_actions(limit: int = 50) -> list[dict]:
    from database import engine
    limit = max(1, min(int(limit), 100))
    with engine.connect() as conn:
        rows = conn.execute(text('''
            SELECT audit_id, actor, role, http_method, route, outcome,
                   http_status, started_at, finished_at
            FROM public.operator_action_audit
            ORDER BY audit_id DESC LIMIT :limit
        '''), {'limit': limit}).mappings().all()
    return [{**dict(r), 'started_at': r['started_at'].isoformat(),
             'finished_at': r['finished_at'].isoformat() if r['finished_at'] else None}
            for r in rows]
