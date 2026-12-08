"""Immutable audit records of model inference; never writes predicted values into FNS facts."""
from __future__ import annotations
from datetime import datetime, timezone
from io import BytesIO
import joblib
import numpy as np
from sqlalchemy import BigInteger, Date, DateTime, Identity, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session
from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.headcount_prediction_service import ClassifierRun, _features, _label
from services.ml_showcase_service import _valid_run


class _JournalBase(DeclarativeBase):
    pass


class PredictionJournal(_JournalBase):
    __tablename__ = 'prediction_journal'
    journal_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, 'sqlite'), Identity(), primary_key=True)
    classifier_run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_batch_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    employer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    predicted_segment: Mapped[str] = mapped_column(String(2), nullable=False)
    source_snapshot_date: Mapped[object] = mapped_column(Date, nullable=False)
    region_code: Mapped[str | None] = mapped_column(String(10))
    okved_code: Mapped[str | None] = mapped_column(String(20))
    organization_name: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    __table_args__ = (UniqueConstraint('classifier_run_id', 'source_batch_id', 'employer_id', name='uq_prediction_journal_case'),)


def _serialize(item, inn):
    return {
        'journal_id': item.journal_id,
        'classifier_run_id': item.classifier_run_id,
        'source_batch_id': item.source_batch_id,
        'inn': inn,
        'name': item.organization_name,
        'predicted_segment': item.predicted_segment,
        'snapshot_date': item.source_snapshot_date.isoformat(),
        'created_at': item.created_at.isoformat() if item.created_at else None,
    }


def save_prediction(run_id: int, batch_id: int, inn: str):
    if run_id <= 0 or batch_id <= 0 or not (isinstance(inn, str) and len(inn) == 10 and inn.isdigit()):
        raise ValueError('Укажи корректную модель, загрузку и десятизначный ИНН.')
    with Session(engine) as session, session.begin():
        run = session.get(ClassifierRun, run_id)
        batch = session.get(ImportBatch, batch_id)
        if not run or not _valid_run(run, batch_id):
            raise LookupError('Обученная модель для выбранной загрузки не найдена.')
        if not batch or batch.status != 'COMPLETED':
            raise LookupError('Завершенная загрузка не найдена.')
        found = session.execute(select(Employer, EmployerObservation).join(
            EmployerObservation, EmployerObservation.employer_id == Employer.employer_id
        ).where(Employer.inn == inn, EmployerObservation.batch_id == batch_id)).one_or_none()
        if found is None:
            raise LookupError('Организация не найдена в выбранной загрузке.')
        employer, observation = found
        if observation.employee_count is not None:
            raise ValueError('Журнал прогнозов предназначен для работодателей с отсутствующей численностью.')
        existing = session.scalar(select(PredictionJournal).where(
            PredictionJournal.classifier_run_id == run_id,
            PredictionJournal.source_batch_id == batch_id,
            PredictionJournal.employer_id == employer.employer_id,
        ))
        if existing is not None:
            return {'saved': False, 'record': _serialize(existing, inn), 'message': 'Прогноз уже зафиксирован ранее. Результат не изменялся.'}
        features = np.asarray([_features(observation.region_code, observation.okved_code, employer.name)], dtype=object)
        # The serialized estimator is loaded only from application-owned DB rows.
        model = joblib.load(BytesIO(run.model_data))
        predicted = str(model.predict(features)[0])
        if predicted not in {'S1', 'S2', 'S3'}:
            raise ValueError('Модель вернула неподдерживаемый сегмент.')
        item = PredictionJournal(classifier_run_id=run_id, source_batch_id=batch_id,
                                 employer_id=employer.employer_id, predicted_segment=predicted,
                                 source_snapshot_date=batch.snapshot_date,
                                 region_code=observation.region_code, okved_code=observation.okved_code,
                                 organization_name=employer.name)
        session.add(item)
        session.flush()
        return {'saved': True, 'record': _serialize(item, inn), 'message': 'Прогноз сохранен отдельно от фактических данных ФНС.'}


def list_predictions(limit: int = 50):
    if not 1 <= limit <= 100:
        raise ValueError('Допустимо от 1 до 100 записей.')
    with Session(engine) as session:
        records = session.execute(select(PredictionJournal, Employer.inn).join(
            Employer, PredictionJournal.employer_id == Employer.employer_id
        ).order_by(PredictionJournal.journal_id.desc()).limit(limit)).all()
        return {'items': [_serialize(item, inn) for item, inn in records]}


def compare_with_batch(journal_id: int, later_batch_id: int):
    if journal_id <= 0 or later_batch_id <= 0:
        raise ValueError('Номера записи и загрузки должны быть положительными.')
    with Session(engine) as session:
        entry = session.get(PredictionJournal, journal_id)
        batch = session.get(ImportBatch, later_batch_id)
        if entry is None:
            raise LookupError('Запись прогноза не найдена.')
        if batch is None or batch.status != 'COMPLETED':
            raise LookupError('Завершенная загрузка не найдена.')
        if batch.snapshot_date <= entry.source_snapshot_date:
            raise ValueError('Для последующей проверки нужен срез с датой строго позже даты исходного прогноза.')
        obs = session.scalar(select(EmployerObservation).where(
            EmployerObservation.employer_id == entry.employer_id,
            EmployerObservation.batch_id == later_batch_id))
        report = {
            'journal_id': entry.journal_id, 'predicted_segment': entry.predicted_segment,
            'source_snapshot_date': entry.source_snapshot_date.isoformat(),
            'comparison_snapshot_date': batch.snapshot_date.isoformat(),
            'employee_year': obs.employee_year if obs else None,
            'actual_count': obs.employee_count if obs else None,
            'actual_segment': None, 'matches': None,
            'status': 'no_observation', 'note': '',
        }
        if obs is None:
            report['note'] = 'Организация отсутствует в поздней загрузке. Проверить прогноз нельзя.'
        elif obs.employee_count is None:
            report['status'] = 'no_fact'
            report['note'] = 'В поздней загрузке численность неизвестна. Проверить прогноз нельзя.'
        elif obs.employee_count == 0:
            report['status'] = 'out_of_scope'
            report['actual_segment'] = 'NO_EMPLOYEES'
            report['note'] = 'Нулевая численность не входит в классы S1, S2 и S3, поэтому совпадение не оценивается.'
        else:
            report['actual_segment'] = _label(obs.employee_count)
            # Publication date alone does not prove the employee count is for a later reporting period.
            model_training = session.get(ClassifierRun, entry.classifier_run_id)
            training_years = session.scalars(select(EmployerObservation.employee_year).where(
                EmployerObservation.batch_id == model_training.batch_id,
                EmployerObservation.employee_count > 0,
                EmployerObservation.employee_year.is_not(None))).all() if model_training else []
            last_training_year = max(training_years) if training_years else None
            report['training_max_employee_year'] = last_training_year
            if obs.employee_year is None or last_training_year is None or obs.employee_year <= last_training_year:
                report['status'] = 'year_not_new'
                report['note'] = 'Факт найден, но более поздний отчетный год по отношению к обучению не подтвержден. Сравнение не оценивается как последующая проверка.'
            else:
                report['status'] = 'compared'
                report['matches'] = report['actual_segment'] == entry.predicted_segment
                report['note'] = 'Сравнение по опубликованной численности за более поздний отчетный год. Одна организация не оценивает общую точность модели.'
        return report


def save_comparison(journal_id,later_batch_id,author):
    from services.rc3_audit_records import ForecastCheck
    from sqlalchemy import inspect
    report=compare_with_batch(journal_id,later_batch_id)
    with Session(engine) as session,session.begin():
        if not inspect(session.connection()).has_table(ForecastCheck.__tablename__):raise ValueError('Не установлена миграция RC3.')
        row=ForecastCheck(journal_id=journal_id,comparison_batch_id=later_batch_id,report=report,author=author)
        session.add(row);session.flush();return {**report,'check_id':row.check_id}


def list_checks(journal_id):
    from services.rc3_audit_records import ForecastCheck
    from sqlalchemy import inspect
    with Session(engine) as session:
        if not inspect(session.connection()).has_table(ForecastCheck.__tablename__):return []
        return [{'check_id':r.check_id,'comparison_batch_id':r.comparison_batch_id,'report':r.report,'author':r.author,'created_at':r.created_at.isoformat()} for r in session.scalars(select(ForecastCheck).where(ForecastCheck.journal_id==journal_id).order_by(ForecastCheck.check_id.desc()).limit(50))]
