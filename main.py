"""FastAPI application composition root.

Legacy endpoints retain their URLs and response shapes.
Business logic remains in existing services until further steps.
"""
from pathlib import Path
from dotenv import load_dotenv
from security.access_v38 import install_security
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from api import system, imports, employers, analysis, results, analytics, profiles, employer_cards, selections, b2b, payroll, comparison, ml_experiment, headcount_prediction, headcount_stability, ml_showcase, cluster_showcase, fns_auto, history_audit, anomalies, quality_monitor, clustering_comparison, prediction_journal, data_quality, enrichment, enrichment_ml, outcomes, outcome_readiness, outcome_temporal, outcome_dataset, outcome_csv, outcome_feature_timing, operator_audit, forecast_gate_v42, bank_demo_experiment, fns_research

from api import data03_ml

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = FastAPI(
    title="Система сегментации работодателей МСП",
    version="1.0.0-rc3",
)
install_security(app)
app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static",
)
for router in (
    data03_ml.router,
    system.router,
    imports.router,
    employers.router,
    analysis.router,
    results.router,
    analytics.router,
    profiles.router,
    employer_cards.router,
    selections.router,
    b2b.router,
    payroll.router,
    comparison.router,
    ml_experiment.router,
    headcount_prediction.router,
    headcount_stability.router,
    ml_showcase.router,
    cluster_showcase.router,
    fns_auto.router,
    history_audit.router,
    anomalies.router,
    quality_monitor.router,
    clustering_comparison.router,
    prediction_journal.router,
    data_quality.router,
    enrichment.router,
    enrichment_ml.router,
    outcomes.router,
    outcome_readiness.router,
    outcome_temporal.router,
    outcome_dataset.router,
    outcome_csv.router,
    outcome_feature_timing.router,
    operator_audit.router,
    forecast_gate_v42.router,
    bank_demo_experiment.router,
    fns_research.router,
):
    app.include_router(router)


@app.get('/api/auth/whoami')
def auth_whoami(request: Request):
    from security.access_v38 import enabled
    if not enabled():
        return {'enabled': False, 'username': 'local', 'role': 'admin'}
    user = request.state.auth_identity
    return {'enabled': True, 'username': user.username, 'role': user.role}
