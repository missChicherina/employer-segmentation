
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# Базовый класс для всех таблиц
class Base(DeclarativeBase):
    pass


# 1. Организации
class Employer(Base):
    __tablename__ = "employer"

    employer_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    inn: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        unique=True,
    )

    name: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    ogrn: Mapped[str | None] = mapped_column(
        String(13),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "inn ~ '^[0-9]{10}$'",
            name="ck_employer_inn",
        ),
    )


# 2. Загрузки данных
class ImportBatch(Base):
    __tablename__ = "import_batch"

    batch_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    source_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    snapshot_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('VALIDATING', 'COMPLETED', 'FAILED')",
            name="ck_import_batch_status",
        ),
    )


# 3. Характеристики организаций в отдельных загрузках
class EmployerObservation(Base):
    __tablename__ = "employer_observation"

    observation_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    employer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("employer.employer_id"),
        nullable=False,
        index=True,
    )

    batch_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("import_batch.batch_id"),
        nullable=False,
        index=True,
    )

    sme_category: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    employee_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    employee_year: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    okved_code: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    region_code: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    registration_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    annual_income: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2),
        nullable=True,
    )

    income_year: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "batch_id",
            "employer_id",
            name="uq_observation_batch_employer",
        ),

        CheckConstraint(
            "employee_count IS NULL OR employee_count >= 0",
            name="ck_observation_employee_count",
        ),

        CheckConstraint(
            "(employee_count IS NULL AND employee_year IS NULL) "
            "OR (employee_count IS NOT NULL AND employee_year IS NOT NULL)",
            name="ck_observation_employee_year",
        ),

        CheckConstraint(
            "annual_income IS NULL OR annual_income >= 0",
            name="ck_observation_annual_income",
        ),

        CheckConstraint(
            "(annual_income IS NULL AND income_year IS NULL) "
            "OR (annual_income IS NOT NULL AND income_year IS NOT NULL)",
            name="ck_observation_income_year",
        ),
    )


# 4. Наборы правил сегментации
class SegmentationRuleSet(Base):
    __tablename__ = "segmentation_rule_set"

    rule_set_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    rules_json: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "name",
            "version",
            name="uq_rule_set_name_version",
        ),

        CheckConstraint(
            "version >= 1",
            name="ck_rule_set_version",
        ),
    )


# 5. Запуски аналитических расчетов
class AnalysisRun(Base):
    __tablename__ = "analysis_run"

    run_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    batch_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("import_batch.batch_id"),
        nullable=False,
        index=True,
    )

    rule_set_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("segmentation_rule_set.rule_set_id"),
        nullable=True,
    )

    method: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    parameters_json: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "method IN ('RULES', 'KMEANS')",
            name="ck_analysis_run_method",
        ),

        CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'FAILED')",
            name="ck_analysis_run_status",
        ),

        CheckConstraint(
            "(method = 'RULES' AND rule_set_id IS NOT NULL) "
            "OR (method = 'KMEANS' AND rule_set_id IS NULL)",
            name="ck_analysis_run_rule_set",
        ),
    )


# 6. Результаты критериальной сегментации
class SegmentResult(Base):
    __tablename__ = "segment_result"

    segment_result_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    run_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("analysis_run.run_id"),
        nullable=False,
        index=True,
    )

    observation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("employer_observation.observation_id"),
        nullable=False,
        index=True,
    )

    segment_code: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    result_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    explanation: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "observation_id",
            name="uq_segment_result_run_observation",
        ),

        CheckConstraint(
            "result_status IN ('ASSIGNED', 'NO_EMPLOYEES', 'MISSING_DATA')",
            name="ck_segment_result_status",
        ),

        CheckConstraint(
            "(result_status = 'ASSIGNED' AND segment_code IS NOT NULL) "
            "OR (result_status <> 'ASSIGNED' AND segment_code IS NULL)",
            name="ck_segment_result_assignment",
        ),
    )


# 7. Результаты кластеризации K-means
class ClusterResult(Base):
    __tablename__ = "cluster_result"

    cluster_result_id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(),
        primary_key=True,
    )

    run_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("analysis_run.run_id"),
        nullable=False,
        index=True,
    )

    observation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("employer_observation.observation_id"),
        nullable=False,
        index=True,
    )

    cluster_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    distance_to_centroid: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "observation_id",
            name="uq_cluster_result_run_observation",
        ),

        CheckConstraint(
            "cluster_number >= 0",
            name="ck_cluster_result_number",
        ),

        CheckConstraint(
            "distance_to_centroid IS NULL OR distance_to_centroid >= 0",
            name="ck_cluster_result_distance",
        ),
    )
