"""Research-only FNS historical cohort extraction.

Run from the project root: python -m scripts.build_fns_cohort --inn-file inns.txt
Requires a working RemoteZip dependency and access to the official FNS site.
Does not save to the application database and never downloads full ZIPs by design.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, date
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from services.fns_historical_cohort import normalize_cohort, scan_cohort_archive, merge_cohort_reports
from services.fns_scan_transport import RetryRemoteZip, checkpoint_key, load_checkpoint, save_checkpoint, open_local_zip

OFFICIAL_PREFIX = 'https://file.nalog.ru/opendata/7707329152-rsmp/'


def _validated_url(value: str):
    from services.fns_auto_service import ARCHIVE_PATTERN
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or parsed.netloc != 'file.nalog.ru' or not parsed.path.startswith('/opendata/7707329152-rsmp/') or parsed.query or parsed.fragment:
        raise ValueError('Разрешены только ZIP-файлы официального набора реестра МСП ФНС.')
    filename=parsed.path.rsplit('/',1)[-1]
    match=ARCHIVE_PATTERN.fullmatch(filename)
    if not match:
        raise ValueError('Имя архива не соответствует формату публикации реестра МСП.')
    try:
        snapshot=datetime.strptime(match.group(1),'%d%m%Y').date()
    except ValueError as exc:
        raise ValueError('Недопустимая дата в имени архива.') from exc
    return snapshot, OFFICIAL_PREFIX+filename


def choose_archives(candidates, years):
    """Choose one July-December release for each requested reporting year.

    Prefer August for consistent elapsed time since July's annual update.
    Never fabricate an archive for a missing year.
    """
    result=[]
    for year in sorted(set(years)):
        eligible=[(d,url) for d,name,url in candidates if d.year==year+1 and d.month>=7]
        if not eligible:
            continue
        selected=min(eligible,key=lambda x:(abs(x[0].month-8),x[0]))
        result.append(selected)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description='Датированная панель ФНС по фиксированным ИНН, без скачивания всего ZIP')
    parser.add_argument('--inn-file', type=Path, help='Текстовый файл, по одному 10-значному ИНН на строку')
    parser.add_argument('--batch-id',type=int,help='Взять до 1000 ИНН из завершенной загрузки приложения')
    parser.add_argument('--year',type=int,action='append',help='Отчетный год, можно повторить (по умолчанию 2022–2025)')
    parser.add_argument('--archive-url',action='append',help='Проверенный официальный URL ZIP для конкретной публикации')
    parser.add_argument('--output',type=Path,default=Path('data/historical_cohort'))
    parser.add_argument('--commit-to-db',action='store_true',help='Явно сохранить только полностью проверенные официальные публикации в PostgreSQL')
    parser.add_argument('--local-archive', action='append', metavar='REPORT_YEAR=FILE', help='Локальный ZIP за указанный отчетный год, вместо удаленного ZIP')
    parser.add_argument('--attempts', type=int, default=3, help='Число попыток чтения каждого XML')
    parser.add_argument('--timeout', type=int, default=90, help='Сетевой тайм-аут одной попытки, секунды')
    parser.add_argument('--checkpoint-every', type=int, default=25, help='Сохранять прогресс после N XML')
    parser.add_argument('--max-files',type=int,default=25000)
    parser.add_argument('--member-order', choices=('filename', 'spread'), default='filename',
                        help='filename: прежний порядок; spread: детерминированный обход XML по SHA-256 имени для более широкого охвата архива')
    parser.add_argument('--max-bytes',type=int,default=1_000_000_000)
    args=parser.parse_args(argv)
    if bool(args.inn_file) == bool(args.batch_id):
        parser.error('Укажи ровно один источник когорты, --inn-file либо --batch-id')
    if args.inn_file:
        inns=normalize_cohort([line.strip() for line in args.inn_file.read_text(encoding='utf-8-sig').splitlines() if line.strip()])
    else:
        from sqlalchemy import select
        from sqlalchemy.orm import Session
        from database import engine
        from models import Employer, EmployerObservation, ImportBatch
        with Session(engine) as session:
            batch=session.get(ImportBatch,args.batch_id)
            if not batch or batch.status!='COMPLETED':
                raise ValueError('Нужна завершенная загрузка.')
            rows=session.scalars(select(Employer.inn).join(EmployerObservation,EmployerObservation.employer_id==Employer.employer_id)
                .where(EmployerObservation.batch_id==args.batch_id).distinct().order_by(Employer.inn).limit(1000)).all()
        inns=normalize_cohort(rows)
    years=args.year or [2022,2023,2024,2025]
    if any(y<2016 or y>datetime.today().year for y in years):
        raise ValueError('Неверный отчетный год.')
    if args.attempts < 1 or args.timeout < 1 or args.checkpoint_every < 1:
        parser.error('Попытки, тайм-аут и частота сохранения должны быть положительными.')
    local_paths = {}
    for item in args.local_archive or []:
        try:
            year_text, path_text = item.split('=', 1)
            year = int(year_text)
        except ValueError:
            parser.error('Формат --local-archive: ГОД=ПУТЬ.zip')
        if year not in years or year in local_paths:
            parser.error('Год локального архива должен присутствовать в --year и не повторяться.')
        path = Path(path_text)
        if not path.is_file():
            parser.error(f'Локальный архив не найден: {path}')
        snap, url = _validated_url(OFFICIAL_PREFIX + path.name)
        if snap.year - (1 if snap.month >= 7 else 2) != year:
            parser.error(f'Имя локального ZIP не соответствует отчетному году {year}.')
        local_paths[year] = path
    if args.archive_url:
        archives = [_validated_url(url) for url in args.archive_url]
    elif set(local_paths) == set(years):
        # Fully offline mode. Filename indicates a claimed source only; it does
        # not cryptographically verify the bytes came from the FNS server.
        archives = []
    else:
        from services.fns_auto_service import _archive_candidates, _read_passport
        archives = choose_archives(_archive_candidates(_read_passport()), years)
    archives = [(snap,url) for snap,url in archives if snap.year - (1 if snap.month>=7 else 2) in years]
    archive_map = {snap.year - (1 if snap.month>=7 else 2): (snap,url) for snap,url in archives}
    for year,path in local_paths.items():
        archive_map[year] = _validated_url(OFFICIAL_PREFIX + path.name)
    if not archive_map:
        raise ValueError('Архивы за запрошенные годы не найдены. Укажите официальные URL либо локальные ZIP.')
    reports = []
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    checkpoint_dir = output / 'checkpoints'
    report_dir = output / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    errors = []
    for report_year in sorted(archive_map):
        snapshot, url = archive_map[report_year]
        source = ((str(local_paths[report_year].resolve()) + ':' + str(local_paths[report_year].stat().st_size) + ':' + str(local_paths[report_year].stat().st_mtime_ns)) if report_year in local_paths else url)
        key = checkpoint_key(source, snapshot.isoformat(), inns)
        checkpoint = checkpoint_dir / f'{report_year}.json'
        cached_file = report_dir / f'{report_year}.json'
        if cached_file.is_file():
            cached = json.loads(cached_file.read_text(encoding='utf-8'))
            if cached.get('key') != key:
                raise ValueError(f'Исторический отчет {report_year} принадлежит другой когорте или источнику. Выберите новый --output.')
            report = cached['report']
            if report.get('complete_scan') is True:
                print(f'Повторный просмотр {report_year} не нужен: использован завершенный отчет. Найдено {report["found"]} ИНН.')
                reports.append(report)
                continue
        try:
            resume = load_checkpoint(checkpoint, key)
            counter = [0]
            def progress(state):
                counter[0] += 1
                if counter[0] % args.checkpoint_every == 0:
                    save_checkpoint(checkpoint, key, state)
                if counter[0] % 500 == 0:
                    print(f'  Обработано XML: {state["examined"]}; найдено ИНН: {len(state["found_rows"])}', flush=True)
                # Last successful state remains in memory for a network interruption.
                progress.last_state = state
            progress.last_state = resume
            print(f'Проверка архива {snapshot.isoformat()} ({"локальный" if report_year in local_paths else "удаленный"}); ранее прочитано {len(resume.get("processed_members", []))} XML')
            archive = open_local_zip(local_paths[report_year]) if report_year in local_paths else RetryRemoteZip(
                url, timeout=args.timeout, attempts=args.attempts)
            with archive:
                report = scan_cohort_archive(archive, snapshot, inns,
                    max_files=args.max_files,max_uncompressed_bytes=args.max_bytes,
                    resume_state=resume,on_progress=progress,member_order=args.member_order)
            report['source_url'] = url
            report['transport'] = 'local' if report_year in local_paths else 'remote-range'
            reports.append(report)
            if report['complete_scan']:
                temp = cached_file.with_suffix('.json.tmp')
                temp.write_text(json.dumps({'key':key,'report':report},ensure_ascii=False), encoding='utf-8')
                temp.replace(cached_file)
                checkpoint.unlink(missing_ok=True)
            else:
                save_checkpoint(checkpoint, key, progress.last_state)
            print(f'  Найдено {report["found"]} из {report["requested"]}; полный проход: {report["complete_scan"]}')
        except (OSError, TimeoutError, ConnectionError, EOFError, zipfile.BadZipFile) as exc:
            if 'progress' in locals():
                save_checkpoint(checkpoint, key, progress.last_state)
            errors.append({'year': report_year, 'source_url': url, 'error': str(exc),
                           'message': 'Архив прерван. После устранения сетевой проблемы повторите ту же команду.'})
            print(f'  Архив {report_year} прерван: {exc}. Контрольная точка сохранена.')
            continue
    # Never fabricate observations from failed publication years.
    panel=merge_cohort_reports(reports)
    output=args.output
    output.mkdir(parents=True,exist_ok=True)
    columns=['inn','name','employee_year','snapshot_date','employee_count','sme_category','okved_code','region_code','source_member','features_verified_prior']
    with (output/'panel.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        writer=csv.DictWriter(fp,fieldnames=columns,extrasaction='ignore',delimiter=';')
        writer.writeheader()
        writer.writerows(panel['observations'])
    metadata={'reporting_years_requested':years,'cohort_size':len(inns),'archive_errors':errors,
              'archive_reports':[{k:v for k,v in r.items() if k!='observations'} for r in reports],
              'panel_summary':{k:v for k,v in panel.items() if k!='observations'},
              'training_approved':False,
              'note':'Нужно дополнительно проверить происхождение, даты публикации признаков и объем выборки до ML.'}
    (output/'provenance.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    if args.commit_to_db:
        if local_paths:
            raise ValueError('Автоматическая запись локальных ZIP в PostgreSQL запрещена без независимого подтверждения целостности официального файла.')
        if errors or len(reports) != len(years) or len(reports) != len(archive_map):
            raise ValueError('Сохранение в PostgreSQL запрещено: не все запрошенные архивы прочитаны.')
        from services.fns_auto_service import _archive_candidates, _read_passport
        official_urls={url for snap,name,url in _archive_candidates(_read_passport())}
        for report in reports:
            if (report['source_url'] not in official_urls or
                not report['complete_scan'] or not report['observations']):
                raise ValueError('Запись в PostgreSQL отменена. Источник отсутствует в официальном каталоге, выборка пуста или сканирование неполное.')
        from import_service import save_import
        from database import engine
        from sqlalchemy import select
        from sqlalchemy.orm import Session
        from models import ImportBatch
        from services.fns_history_provenance import record_source
        # Refuse a replay before ANY writes. The source name is deterministic.
        for report in reports:
            snapshot=date.fromisoformat(report['snapshot_date'])
            name=f"FNS_HIST_{snapshot:%Y%m%d}_{report['found']}_{report['source_url'].rsplit('/',1)[-1]}"
            with Session(engine) as session:
                exists=session.scalar(select(ImportBatch.batch_id).where(ImportBatch.source_name==name,
                    ImportBatch.snapshot_date==snapshot,ImportBatch.status=='COMPLETED'))
                if exists is not None:
                    raise ValueError(f'Исторический срез уже сохранен как загрузка № {exists}. Дублирование отменено.')
        saved=[]
        for report in reports:
            snapshot=date.fromisoformat(report['snapshot_date'])
            name=f"FNS_HIST_{snapshot:%Y%m%d}_{report['found']}_{report['source_url'].rsplit('/',1)[-1]}"
            records=[{k:v for k,v in row.items() if k not in ('source_member','source_member_sha256','snapshot_date','features_verified_prior')}
                     for row in report['observations']]
            result=save_import(records,name,snapshot)
            record_source(engine,batch_id=result['batch_id'],source_url=report['source_url'],
                snapshot_date=snapshot,rows=report['observations'],
                cohort_size=len(inns),member_count=report['xml_members_read'],index_verified=True)
            saved.append(result['batch_id'])
        metadata['saved_batch_ids']=saved
        (output/'provenance.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
        print('Сохраненные загрузки:',saved)
    print('Сформированы:',output/'panel.csv',output/'provenance.json')
    if errors:
        print('Не все архивы обработаны. Перезапустите команду для продолжения по контрольным точкам.')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
