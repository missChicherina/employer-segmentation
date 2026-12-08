"""Add only RC3-owned tables; run once after database backup. Idempotent."""
from database import engine
from services.temporal_registry import RegistryBase
from services import working_records, rc3_audit_records

if __name__ == '__main__':
    with engine.begin() as conn:
        RegistryBase.metadata.create_all(conn)
    print('RC3: служебные таблицы созданы или уже существуют. Исходные таблицы не изменены.')
