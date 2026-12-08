"""Маршруты рабочих подборок."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from services import selection_service as service

router = APIRouter()


class NewSelection(BaseModel):
    batch_id: int = Field(ge=1)
    run_id: int = Field(ge=1)
    scenario: str
    title: str


class EmployerInput(BaseModel):
    inn: str = Field(pattern=r"^[0-9]{10}$")


@router.get("/api/selections")
def list_selections():
    return service.list_selections()


@router.post("/api/selections", status_code=201)
def create_selection(data: NewSelection):
    try:
        return service.create_selection(
            data.batch_id, data.run_id, data.scenario, data.title
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get("/api/selections/{selection_id}")
def get_selection(selection_id: int):
    try:
        return service.get_selection(selection_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/api/selections/{selection_id}/employers")
def add_employer(selection_id: int, data: EmployerInput):
    try:
        return service.add_employer(selection_id, data.inn)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@router.delete("/api/selections/{selection_id}/employers/{inn}")
def remove_employer(selection_id: int, inn: str):
    if len(inn) != 10 or not inn.isascii() or not inn.isdecimal():
        raise HTTPException(422, "ИНН должен содержать 10 цифр.")
    try:
        return service.remove_employer(selection_id, inn)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/api/selections/{selection_id}/export")
def export_selection(selection_id: int):
    try:
        content = service.selection_csv(selection_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="selection_{selection_id}.csv"'},
    )


class BulkFilters(BaseModel):
    segment: str | None = None
    region_code: str | None = None
    okved_class: str | None = None
    preview: bool = False


@router.post("/api/selections/{selection_id}/bulk-add")
def bulk_add(selection_id: int, data: BulkFilters):
    try:
        return service.bulk_add_by_filters(
            selection_id, segment=data.segment, region_code=data.region_code,
            okved_class=data.okved_class, preview=data.preview,
        )
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
