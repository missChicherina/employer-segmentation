"""API сравнения сохраненных рабочих подборок."""
from fastapi import APIRouter, HTTPException, Query

from services.comparison_service import compare_selections

router = APIRouter()


@router.get("/api/comparison/selections")
def compare(first_id: int = Query(ge=1), second_id: int = Query(ge=1)):
    try:
        return compare_selections(first_id, second_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
