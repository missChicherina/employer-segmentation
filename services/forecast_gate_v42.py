"""V42: point-in-time guarded research experiments.

No artificial outcomes, no database writes, no implicit trust in a filename.
Pass rows obtained from the user's existing persistence layer.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Any


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.date() if hasattr(value, 'hour') else value
    return date.fromisoformat(str(value)[:10])


def band(count: int | None) -> str | None:
    if count is None:
        return None
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError('Некорректная численность работников')
    if count == 0:
        return 'NO_EMPLOYEES'
    if count <= 15:
        return 'S1'
    if count <= 50:
        return 'S2'
    return 'S3'


def transition_candidates(observations: list[dict]) -> dict:
    """Build (t-1, t) -> (t+1) only from consecutive reporting years.

    Every row: inn, employee_year, employee_count, snapshot_date;
    optionally region_code, okved_code. The t+1 observation must have become
    available AFTER the latest feature snapshot. Conflicts invalidate a year.
    """
    years = defaultdict(lambda: defaultdict(list))
    for row in observations:
        inn = str(row.get('inn') or '').strip()
        year = row.get('employee_year')
        count = row.get('employee_count')
        snap = _date(row.get('snapshot_date'))
        if not inn or not isinstance(year, int) or isinstance(year, bool) or count is None or snap is None:
            continue
        if isinstance(count, bool) or not isinstance(count, int) or count < 0 or year < 1900:
            continue
        if year >= snap.year + 1:  # no future report year
            continue
        years[inn][year].append({**row, 'snapshot_date': snap})

    canonical = {}
    duplicate_publications = 0
    contradictory_years = 0
    for inn, by_year in years.items():
        for year, group in by_year.items():
            if len(group) > 1:
                duplicate_publications += len(group) - 1
            if len({r['employee_count'] for r in group}) > 1:
                contradictory_years += 1
                continue
            # earliest publication known for historical availability
            canonical[(inn, year)] = min(group, key=lambda r: r['snapshot_date'])

    samples = []
    excluded_nonpositive = 0
    excluded_publication_order = 0
    for (inn, t), current in sorted(canonical.items()):
        prev, future = canonical.get((inn, t-1)), canonical.get((inn, t+1))
        if prev is None or future is None:
            continue
        if min(prev['employee_count'],current['employee_count'],future['employee_count']) <= 0:
            excluded_nonpositive += 1
            continue
        cutoff = max(prev['snapshot_date'], current['snapshot_date'])
        if future['snapshot_date'] <= cutoff:
            excluded_publication_order += 1
            continue
        # Region and OKVED sourced from the t-year record, not a future record.
        samples.append({'inn': inn, 'anchor_year': t,
            'previous_count': prev['employee_count'], 'current_count': current['employee_count'],
            'region_code': current.get('region_code') or '',
            'okved_code': current.get('okved_code') or '',
            'previous_band': band(prev['employee_count']),
            'current_band': band(current['employee_count']),
            'target_band': band(future['employee_count']),
            'features_available_at': cutoff.isoformat(),
            'features_verified_prior': (prev.get('features_verified_prior') is True and
                                        current.get('features_verified_prior') is True),
            'target_source_verified': future.get('features_verified_prior') is True,
            'target_available_at': future['snapshot_date'].isoformat()})

    split = temporal_split(samples, 'anchor_year')
    # Snapshot dates alone cannot establish the real point in time at which
    # each individual feature was available. Never silently approve training.
    provenance_verified = all(s.get('features_verified_prior') is True and
                              s.get('target_source_verified') is True for s in samples) and bool(samples)
    split['provenance_verified'] = provenance_verified
    if not provenance_verified:
        split['reasons'].append('Не подтверждены даты доступности исторических признаков или происхождение целевых меток.')
    # A label learned before the test period starts must really be published
    # before that cutoff, not just belong to an earlier reporting year.
    if split['test']:
        test_cutoff = min(_date(r['features_available_at']) for r in split['test'])
        # Same-day availability is allowed: a published source can provide the
        # preceding year's label and the test year's features together.
        late_train = [r for r in split['train'] if _date(r['target_available_at']) > test_cutoff]
        if late_train:
            split['reasons'].append('Часть обучающих меток опубликована после начала тестового периода.')
    split['ready'] = not split['reasons']
    return {'eligible_samples': len(samples), 'unique_employers': len({s['inn'] for s in samples}),
        'reporting_years': sorted({year for _, year in canonical}),
        'duplicate_publications_ignored': duplicate_publications,
        'conflicting_employer_years_excluded': contradictory_years,
        'nonpositive_triplets_excluded': excluded_nonpositive,
        'publication_order_excluded': excluded_publication_order,
        'samples': samples, 'split': split,
        'training_allowed': split['ready'],
        'note': 'Проверка временной структуры не подтверждает происхождение и дату публикации каждого отдельного признака.'}


def temporal_split(rows: list[dict], key: str, min_train: int = 30,
                   min_test: int = 10) -> dict:
    values = sorted({r[key] for r in rows})
    last = values[-1] if values else None
    train = [r for r in rows if last is not None and r[key] < last]
    test = [r for r in rows if last is not None and r[key] == last]
    reasons = []
    if len(values) < 2: reasons.append('Нужны минимум два периода сформированных обучающих примеров.')
    if len(train) < min_train: reasons.append(f'В обучении требуется минимум {min_train} наблюдений.')
    if len(test) < min_test: reasons.append(f'В проверке требуется минимум {min_test} наблюдений.')
    return {'train': train, 'test': test, 'test_period': last,
            'train_count': len(train), 'test_count': len(test),
            'ready': not reasons, 'reasons': reasons}


def payroll_candidates(outcomes: list[dict], min_total: int = 100) -> dict:
    """Strictly filter confirmed, reviewed, point-in-time eligible CRM outcomes.

    Dataset adapter must supply independently verified feature-availability
    boolean; mere source snapshot <= contact date is NOT sufficient.
    """
    rejected = Counter()
    per_inn = defaultdict(list)
    for row in outcomes:
        if row.get('scenario') != 'PAYROLL':
            continue
        if row.get('is_demo') is not False:
            rejected['учебный или неизвестный режим импорта'] += 1; continue
        if row.get('source_review') != 'REVIEWED' or not row.get('result_document_ref'):
            rejected['нет проверки документального основания'] += 1; continue
        if row.get('status') not in {'WON', 'LOST'}:
            rejected['нет подтвержденного исхода'] += 1; continue
        contact = _date(row.get('contact_date'))
        result = _date(row.get('result_date'))
        snap = _date(row.get('snapshot_date'))
        if contact is None or result is None or result < contact or snap is None or snap > contact:
            rejected['некорректные даты или срез после обращения'] += 1; continue
        if row.get('features_verified_prior') is not True:
            rejected['не подтверждена доступность признаков до обращения'] += 1; continue
        inn = str(row.get('inn') or '')
        if not inn:
            rejected['отсутствует ИНН'] += 1; continue
        per_inn[inn].append({**row, 'contact_date': contact, 'result_date': result,
                             'contact_month': contact.strftime('%Y-%m')})
    eligible = []
    for inn, rows in per_inn.items():
        if len(rows) != 1:
            rejected['повторные обращения по одному ИНН'] += len(rows)
        else:
            eligible.append(rows[0])
    split = temporal_split(eligible, 'contact_month', min_train=60, min_test=20)
    # An outcome from a previous month must be known before the test month
    # begins. Otherwise a model could learn from decisions made in the future.
    if split['test']:
        first_contact = min(r['contact_date'] for r in split['test'])
        late = [r for r in split['train'] if r['result_date'] >= first_contact]
        if late:
            rejected['исходы обучения стали известны после начала проверки'] += len(late)
            split['train'] = [r for r in split['train'] if r['result_date'] < first_contact]
            split['train_count'] = len(split['train'])
    outcome_counts = Counter(r['status'] for r in eligible)
    months = sorted({r['contact_month'] for r in eligible})
    reasons = list(split['reasons'])
    if split['train_count'] < 60:
        reasons.append('После проверки дат в обучении осталось менее 60 наблюдений.')
    if len(eligible) < min_total: reasons.append(f'Нужно минимум {min_total} независимых организаций.')
    if len(months) < 3: reasons.append('Нужны обращения не менее чем в трех календарных месяцах.')
    for label in ('WON','LOST'):
        if outcome_counts[label] < 20: reasons.append(f'Не менее 20 подтвержденных исходов {label}.')
        if sum(r['status']==label for r in split['train']) < 10: reasons.append(f'В обучении требуется минимум 10 исходов {label}.')
        if sum(r['status']==label for r in split['test']) < 5: reasons.append(f'В тесте требуется минимум 5 исходов {label}.')
    return {'total_eligible':len(eligible), 'successes':outcome_counts['WON'],
        'refusals':outcome_counts['LOST'],'months':months, 'excluded':dict(rejected),
        'split':split, 'training_allowed':not reasons, 'blockers':reasons,
        'eligible_rows':eligible,
        'note':'Наличие REVIEWED означает ручной просмотр, а не независимое подтверждение подлинности. ' \
               'Вероятности банковских подключений без проверенных исходов не рассчитываются.'}


def transition_experiment(audit: dict) -> dict:
    """Train a minimal guarded baseline and logistic model; evaluation by year.

    Only categorical historical labels S1/S2/S3 are supported. Does not save model.
    """
    if not audit.get('training_allowed'):
        raise ValueError('Обучение запрещено. ' + '; '.join(audit['split']['reasons']))
    from sklearn.compose import ColumnTransformer
    from sklearn.dummy import DummyClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import balanced_accuracy_score, f1_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    import pandas as pd
    train, test = audit['split']['train'], audit['split']['test']
    features = ['previous_count','current_count','region_code','okved_code']
    xtrain = pd.DataFrame(train)[features]; xtest = pd.DataFrame(test)[features]
    ytrain = [r['target_band'] for r in train]; ytest = [r['target_band'] for r in test]
    if len(set(ytrain)) < 2:
        raise ValueError('В обучении нужен минимум два класса переходов.')
    transformer = ColumnTransformer([
        ('number', Pipeline([('imputer',SimpleImputer(strategy='median')),
                             ('scale',StandardScaler())]),features[:2]),
        ('category', OneHotEncoder(handle_unknown='ignore'),features[2:])])
    scores=[]
    for name, model in [('dummy',DummyClassifier(strategy='most_frequent')),
                        ('logreg',LogisticRegression(max_iter=500,class_weight='balanced'))]:
        pipe=Pipeline([('features',transformer),('model',model)])
        pipe.fit(xtrain,ytrain)
        preds=pipe.predict(xtest)
        scores.append({'model':name, 'macro_f1':round(float(f1_score(ytest,preds,average='macro',zero_division=0)),5),
                       'balanced_accuracy':round(float(balanced_accuracy_score(ytest,preds)),5)})
    return {'scores':scores, 'test_year':audit['split']['test_period'],
            'train_count':len(train), 'test_count':len(test),
            'note':'Диагностическое сравнение на временном разделении; модели не сохраняются.'}


def payroll_experiment(audit: dict) -> dict:
    """Train only from fully eligible source-reviewed historical observations."""
    if not audit.get('training_allowed'):
        raise ValueError('Обучение запрещено. ' + '; '.join(audit['blockers']))
    from sklearn.compose import ColumnTransformer
    from sklearn.dummy import DummyClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import balanced_accuracy_score, f1_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    from sklearn.impute import SimpleImputer
    import pandas as pd
    training, testing = audit['split']['train'], audit['split']['test']
    cols = ['region_code','okved_code','employee_count']
    train = pd.DataFrame(training)[cols]; test = pd.DataFrame(testing)[cols]
    if any(c not in train for c in cols):
        raise ValueError('Не хватает признаков, известных до обращения.')
    ytrain = [int(r['status']=='WON') for r in training]
    ytest = [int(r['status']=='WON') for r in testing]
    transformer=ColumnTransformer([
        ('categorical',OneHotEncoder(handle_unknown='ignore'),cols[:2]),
        ('number',Pipeline([('imputer',SimpleImputer(strategy='median')),
                            ('scale',StandardScaler())]),cols[2:])])
    scores=[]
    for name,model in [('dummy',DummyClassifier(strategy='most_frequent')),
                       ('logreg',LogisticRegression(max_iter=500, class_weight='balanced'))]:
        pipe=Pipeline([('features',transformer),('model',model)])
        pipe.fit(train,ytrain)
        predicted=pipe.predict(test)
        scores.append({'model':name,
                       'macro_f1':round(float(f1_score(ytest,predicted,average='macro',zero_division=0)),5),
                       'balanced_accuracy':round(float(balanced_accuracy_score(ytest,predicted)),5)})
    return {'scores':scores, 'test_month':audit['split']['test_period'],
            'train_count':len(training),'test_count':len(testing),
            'note':'Эксперимент на подтвержденных исторических исходах, без сохранения модели.'}
