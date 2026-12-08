from datetime import date
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError
from import_service import read_employers_file, save_import
from services.batch_service import list_import_batches

router = APIRouter()

@router.post("/api/imports", status_code=201)
def upload_employers(
    file: UploadFile = File(...),
    snapshot_date: date = Form(...),
):
    """Загрузка сведений об организациях."""

    maximum_size = 5 * 1024 * 1024

    filename = (
        (file.filename or "")
        .replace("\\", "/")
        .split("/")[-1]
    )

    if (
        not filename
        or len(filename) > 200
        or not filename.lower().endswith((".csv", ".xlsx"))
    ):
        raise HTTPException(
            status_code=400,
            detail="Выбери файл CSV или XLSX с коротким именем.",
        )

    content = file.file.read(maximum_size + 1)

    if len(content) > maximum_size:
        raise HTTPException(
            status_code=413,
            detail="Размер файла превышает 5 МБ.",
        )

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Загруженный файл пуст.",
        )

    try:
        records = read_employers_file(
            content,
            filename,
            snapshot_date,
        )

        return save_import(
            records,
            filename,
            snapshot_date,
        )

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="Конфликт данных при сохранении загрузки.",
        ) from error

@router.get("/api/batches")
def get_import_batches():
    """История загрузок из сервисного слоя."""
    return list_import_batches()
