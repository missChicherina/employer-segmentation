from fastapi import APIRouter, HTTPException, Query
from services.data03_ml import run
router=APIRouter(prefix='/api/data03', tags=['DATA-03'])

@router.get('/{scenario}/experiment')
def experiment(scenario: str, inn: str | None=Query(None, pattern=r'^\d{10}$'),
               batch_2025: int | None=Query(None,gt=0), batch_2024: int | None=Query(None,gt=0),
               batch_2023: int | None=Query(None,gt=0)):
    try:
        if batch_2025 is not None:
            from services.data03_db import run_batches
            return run_batches(scenario,inn,batch_2025,batch_2024,batch_2023)
        if batch_2023 is not None or batch_2024 is not None:
            raise ValueError('Укажите загрузку за 2025 год.')
        result=run(scenario, inn);result['data_source']='BUNDLED_DATA03'
        return result
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, 'Пакет DATA-03 недоступен.') from exc

# RC3: training is an explicit mutation; applying a stored model is read-only.
@router.post('/{scenario}/train')
def train_saved(scenario: str, batch_2025: int=Query(...,gt=0),
                inn: str|None=Query(None,pattern=r'^\d{10}$'),
                batch_2024: int|None=Query(None,gt=0),batch_2023: int|None=Query(None,gt=0)):
    from services.temporal_registry import train
    try: return train(scenario,inn,batch_2025,batch_2024,batch_2023)
    except (ValueError,KeyError) as exc: raise HTTPException(422,str(exc)) from exc

@router.get('/{scenario}/saved')
def saved(scenario: str,batch_2025: int=Query(...,gt=0)):
    from services.temporal_registry import listing
    try: return listing(scenario,batch_2025)
    except ValueError as exc: raise HTTPException(422,str(exc)) from exc

@router.get('/{scenario}/saved/{run_id}/predict')
def predict_saved(scenario: str,run_id: int,inn: str=Query(...,pattern=r'^\d{10}$')):
    from services.temporal_registry import predict
    try: return predict(scenario,run_id,inn)
    except (ValueError,KeyError) as exc: raise HTTPException(422,str(exc)) from exc
