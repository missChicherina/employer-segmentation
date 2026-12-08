"""Read-only, clearly identified synthetic bank model comparisons."""
from fastapi import APIRouter, HTTPException
from services.bank_synthetic_experiment import run_synthetic_experiment

router=APIRouter(prefix='/api/bank-demo',tags=['synthetic-bank-demonstration'])

@router.get('/{scenario}/experiment')
def demo_experiment(scenario:str):
    try:
        return run_synthetic_experiment(scenario)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
