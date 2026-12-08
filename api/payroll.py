"""HTTP-интерфейс предварительного отбора для зарплатных проектов."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import payroll_service

router = APIRouter()


class PayrollTarget(BaseModel):
    segment: str | None = None
    category: str | None = None
    min_employees: int | None = Field(default=None, ge=1)
    max_employees: int | None = Field(default=None, ge=1)
    region_code: str | None = None
    okved_class: str | None = None
    preview: bool = True


@router.post("/api/selections/{selection_id}/payroll-target")
def payroll_target(selection_id: int, data: PayrollTarget):
    try:
        return payroll_service.payroll_target(
            selection_id, segment=data.segment, category=data.category,
            min_employees=data.min_employees, max_employees=data.max_employees,
            region_code=data.region_code, okved_class=data.okved_class,
            preview=data.preview,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
