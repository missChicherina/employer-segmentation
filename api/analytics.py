from fastapi import APIRouter
from services.analytics_service import build_rules_analytics

router = APIRouter()

@router.get("/api/runs/{run_id}/analytics")
def get_rules_analytics(run_id: int):
    """Return stored analytics for a completed RULES run."""
    return build_rules_analytics(run_id)
