"""Маршрут отбора организаций для B2B-подборок."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import b2b_service

router = APIRouter()


class B2BTarget(BaseModel):
    segment: str | None = None
    category: str | None = None
    min_employees: int | None = Field(default=None, ge=1)
    max_employees: int | None = Field(default=None, ge=1)
    region_code: str | None = None
    okved_class: str | None = None
    preview: bool = True


@router.post("/api/selections/{selection_id}/b2b-target")
def b2b_target(selection_id: int, data: B2BTarget):
    try:
        return b2b_service.target_employers(
            selection_id, segment=data.segment, category=data.category,
            min_employees=data.min_employees, max_employees=data.max_employees,
            region_code=data.region_code, okved_class=data.okved_class,
            preview=data.preview,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
