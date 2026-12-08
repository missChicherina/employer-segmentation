from fastapi import APIRouter, HTTPException
from segmentation import run_segmentation_by_batch_id
from clustering import run_clustering_by_batch_id

router = APIRouter()

@router.post("/api/batches/{batch_id}/segment")
def segment_import_batch(batch_id: int):
    """Запускает сегментацию выбранной загрузки."""

    try:
        return run_segmentation_by_batch_id(batch_id)

    except LookupError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error),
        ) from error

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

@router.post("/api/batches/{batch_id}/cluster")
def cluster_import_batch(batch_id: int):
    """Запускает K-means для выбранной загрузки."""

    try:
        return run_clustering_by_batch_id(batch_id)

    except LookupError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error),
        ) from error

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

