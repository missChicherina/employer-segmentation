"""HTTP endpoints for imported employer observations."""
from fastapi import APIRouter, HTTPException
from services.employer_service import list_employers

router = APIRouter()

@router.get("/api/employers")
def get_employers(batch_id: int):
    try:
        return list_employers(batch_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
