"""Read-only preflight; does not execute migrations or modify data."""
from sqlalchemy import inspect

REQUIRED = {
    'employer': {'employer_id','inn','name'},
    'import_batch': {'batch_id','source_name','snapshot_date','status'},
    'employer_observation': {'observation_id','employer_id','batch_id','employee_count','employee_year','region_code','okved_code','sme_category'},
    'segmentation_rule_set': set(), 'analysis_run': set(), 'segment_result': set(), 'cluster_result': set(),
    'employer_selection': set(), 'employer_selection_item': set(),
    'ml_classifier_run': {'run_id','batch_id','parameters_json','model_data'},
    'prediction_journal': {'journal_id','source_snapshot_date','source_batch_id'},
    'enrichment_import': {'import_id','batch_id','source_snapshot_date','sha256','source_code'},
    'enrichment_record': {'import_id','employer_id','annual_income','income_year','registration_date'},
    'business_outcome': {'outcome_id','import_id','batch_id','scenario','contact_date','result_date','status'},
    'outcome_import_audit': {'import_id','is_demo','sha256'},
    'outcome_source_review': {'import_id','reviewed_by','reviewer_role'},
    'operator_action_audit': set(),
    'rc3_temporal_run': {'run_id','scenario','batch_id','report','model_data','created_at'},
    'rc3_working_revision': {'revision_id','batch_id','inn','values','archived','author','reason'},
    'rc3_enrichment_copy': {'copy_id','original_import_id','new_import_id','target_batch_id'},
    'rc3_forecast_check': {'check_id','journal_id','comparison_batch_id','report'},
    'rc3_control_outcome': {'outcome_id','batch_id','inn','scenario','status','contact_date','result_date'},
    'historical_batch_source': {'batch_id','source_index_verified','reporting_year'},
}

def check(connection):
    inspector=inspect(connection)
    tables=set(inspector.get_table_names())
    errors=[]
    for table, columns in REQUIRED.items():
        if table not in tables:
            errors.append(f'Нет таблицы {table}')
        else:
            missing=columns-{c['name'] for c in inspector.get_columns(table)}
            if missing:
                errors.append(f'{table}: отсутствуют поля {", ".join(sorted(missing))}')
    return errors

def main():
    from database import engine
    with engine.connect() as conn:
        errors=check(conn)
    if errors:
        print('\n'.join(errors)); print('Сверьте схему с миграциями 005–016. DDL не выполнялся.'); return 2
    print('Проверка наличия таблиц и обязательных столбцов пройдена.'); return 0

if __name__=='__main__':
    raise SystemExit(main())
