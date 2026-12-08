"""V39. Admin-only, read-only inspection of actions that changed data."""
from fastapi import APIRouter, HTTPException, Query, Request
from security.access_v38 import enabled
from security.action_audit_v39 import recent_actions

router = APIRouter(prefix='/api/operator-audit', tags=['operator-audit'])


@router.get('/recent')
def audit_recent(request: Request, limit: int = Query(50, ge=1, le=100)):
    # In protected mode the middleware also enforces administrator permissions.
    if not enabled():
        raise HTTPException(status_code=403, detail='Включи авторизацию для просмотра журнала.')
    identity = getattr(request.state, 'auth_identity', None)
    if identity is None or identity.role != 'admin':
        raise HTTPException(status_code=403, detail='Журнал доступен только администратору.')
    return {'items': recent_actions(limit), 'note': 'STARTED означает, что итог операции не подтвержден.'}
