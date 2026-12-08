"""Persist controlled temporal runs; the API never accepts serialized models.
Model binaries are generated only on this server and stored in PostgreSQL.
"""
from datetime import datetime, timezone
from io import BytesIO
from hashlib import sha256
from pathlib import Path
import joblib
import sklearn
from sqlalchemy import BigInteger, Integer, String, LargeBinary, JSON, DateTime, select, inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session
from services.data03_ml import ROOT, ORIGIN, features, segment

class RegistryBase(DeclarativeBase):
    pass

class TemporalRun(RegistryBase):
    __tablename__ = 'rc3_temporal_run'
    run_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer,'sqlite'),primary_key=True,autoincrement=True)
    scenario: Mapped[str] = mapped_column(String(16),nullable=False)
    batch_id: Mapped[int] = mapped_column(BigInteger,nullable=False,index=True)
    report: Mapped[dict] = mapped_column(JSON,nullable=False)
    model_data: Mapped[bytes] = mapped_column(LargeBinary,nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc))


def _engine():
    from database import engine
    return engine


def _require_table(session):
    if not inspect(session.connection()).has_table(TemporalRun.__tablename__):
        raise ValueError('Не установлена миграция RC3. Выполните python -m scripts.migrate_rc3.')


def _hashes(scenario):
    files=['2025_employers.csv']+(['2023_employers.csv','2024_employers.csv'] if scenario=='TRANSITIONS' else ['2025_enrichment.csv','2025_crm_B2B_PAYROLL.csv'])
    return {f:sha256((ROOT/f).read_bytes()).hexdigest() for f in files}


def train(scenario,inn,batch_2025,batch_2024=None,batch_2023=None):
    from services.data03_db import run_batches
    with Session(_engine()) as s: _require_table(s)
    models={}
    result=run_batches(scenario,inn,batch_2025,batch_2024,batch_2023,fitted_models=models)
    buf=BytesIO();joblib.dump(models,buf,compress=3)
    result['sklearn_version']=sklearn.__version__
    result['source_hashes']=_hashes(scenario)
    result['model_sha256']=sha256(buf.getvalue()).hexdigest()
    result['scenario']=scenario
    with Session(_engine()) as s,s.begin():
        row=TemporalRun(scenario=scenario,batch_id=batch_2025,report=result,model_data=buf.getvalue())
        s.add(row);s.flush(); run_id=row.run_id
    return {**result,'saved_run_id':run_id}


def listing(scenario,batch_id):
    if scenario not in {'B2B','PAYROLL','TRANSITIONS'}: raise ValueError('Неизвестный сценарий.')
    with Session(_engine()) as s:
        _require_table(s)
        rows=s.scalars(select(TemporalRun).where(TemporalRun.scenario==scenario,TemporalRun.batch_id==batch_id).order_by(TemporalRun.run_id.desc()).limit(50)).all()
        return [{'run_id':r.run_id,'scenario':r.scenario,'batch_ids':r.report['batch_ids'],'created_at':r.created_at.isoformat(),'sklearn_version':r.report.get('sklearn_version'),'scores':r.report['scores']} for r in rows]


def predict(scenario,run_id,inn):
    from services.data03_db import load_snapshot,load_bank_inputs
    with Session(_engine()) as s:
        _require_table(s); r=s.get(TemporalRun,run_id)
        if r is None or r.scenario!=scenario: raise ValueError('Сохраненный эксперимент не найден.')
        report=dict(r.report)
        if report.get('origin')!=ORIGIN or report.get('production_approved') is not False or report.get('sklearn_version')!=sklearn.__version__:
            raise ValueError('Версия или происхождение модели не совпадает. Требуется повторное обучение.')
        if report.get('source_hashes')!=_hashes(scenario) or report.get('model_sha256')!=sha256(r.model_data).hexdigest():
            raise ValueError('Контрольная сумма модели или набора изменилась.')
        current=load_snapshot(s,r.batch_id,2025)
        if inn not in current: raise ValueError('ИНН отсутствует в исходной загрузке.')
        if scenario=='TRANSITIONS':
            if not segment(current[inn]): raise ValueError('Нет положительной численности для прогноза.')
            for year in (2023,2024): load_snapshot(s,report['batch_ids'][str(year)],year)
            query=features(current[inn])
        else:
            _,extra=load_bank_inputs(s,r.batch_id);query=features(current[inn],extra[inn])
        models=joblib.load(BytesIO(r.model_data))
        predictions=[{'model':name,'prediction':str(model.predict([query])[0])} for name,model in models.items()]
        return {**report,'predictions':predictions,'saved_run_id':run_id,'applied_without_training':True}
