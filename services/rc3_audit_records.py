from datetime import datetime, timezone
from sqlalchemy import BigInteger, Integer, String, JSON, DateTime
from sqlalchemy.orm import Mapped,mapped_column
from services.temporal_registry import RegistryBase

class EnrichmentCopy(RegistryBase):
    __tablename__='rc3_enrichment_copy'
    copy_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,'sqlite'),primary_key=True,autoincrement=True)
    original_import_id: Mapped[int]=mapped_column(BigInteger,nullable=False)
    new_import_id: Mapped[int]=mapped_column(BigInteger,nullable=False,unique=True)
    target_batch_id: Mapped[int]=mapped_column(BigInteger,nullable=False)
    author: Mapped[str]=mapped_column(String(100),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc))

class ForecastCheck(RegistryBase):
    __tablename__='rc3_forecast_check'
    check_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,'sqlite'),primary_key=True,autoincrement=True)
    journal_id: Mapped[int]=mapped_column(BigInteger,nullable=False,index=True)
    comparison_batch_id: Mapped[int]=mapped_column(BigInteger,nullable=False)
    report: Mapped[dict]=mapped_column(JSON,nullable=False)
    author: Mapped[str]=mapped_column(String(100),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc))

# Isolated manual CRM exercises; never read by the production label pipeline.
from sqlalchemy import Date, UniqueConstraint
from datetime import date
class ControlOutcome(RegistryBase):
    __tablename__='rc3_control_outcome'
    outcome_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,'sqlite'),primary_key=True,autoincrement=True)
    batch_id: Mapped[int]=mapped_column(BigInteger,nullable=False,index=True)
    inn: Mapped[str]=mapped_column(String(10),nullable=False)
    scenario: Mapped[str]=mapped_column(String(16),nullable=False)
    contact_date: Mapped[date]=mapped_column(Date,nullable=False)
    status: Mapped[str]=mapped_column(String(16),nullable=False)
    result_date: Mapped[date|None]=mapped_column(Date)
    document_ref: Mapped[str]=mapped_column(String(200),nullable=False)
    result_document_ref: Mapped[str|None]=mapped_column(String(200))
    author: Mapped[str]=mapped_column(String(100),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc))
    __table_args__=(UniqueConstraint('batch_id','inn','scenario','contact_date',name='uq_rc3_control_outcome'),)
