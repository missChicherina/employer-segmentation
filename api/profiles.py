"""API профилей групп работодателей."""
from fastapi import APIRouter
from services.profile_service import get_run_profiles

router = APIRouter()

@router.get("/api/runs/{run_id}/profiles")
def read_profiles(run_id: int):
    return get_run_profiles(run_id)
