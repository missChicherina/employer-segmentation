"""Reproducible, bounded extraction of the SAME legal entities from FNS SME ZIPs.

The archive must be supplied by the caller; a RemoteZip handle is supported.
Nothing here invents missing years or confirms a publication timestamp.
The output is a research dataset, not an approved training dataset.
"""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
from datetime import date
import re
from typing import Any

MAX_XML_BYTES = 12 * 1024 * 1024

MAX_TARGETS = 1000
DEFAULT_MAX_FILES = 25000
DEFAULT_MAX_BYTES = 1_000_000_000


def normalize_cohort(inns: list[str]) -> set[str]:
    if not isinstance(inns, list) or not inns or len(inns) > MAX_TARGETS:
        raise ValueError(f'Нужен список от 1 до {MAX_TARGETS} ИНН.')
    clean = [str(value).strip() for value in inns]
    if any(re.fullmatch(r'\d{10}', value) is None for value in clean):
        raise ValueError('Допускаются только ИНН юридических лиц из 10 цифр.')
    if len(set(clean)) != len(clean):
        raise ValueError('В когорте обнаружены повторные ИНН.')
    return set(clean)


def scan_cohort_archive(archive: Any, snapshot: date, cohort: set[str], *,
                        max_files: int = DEFAULT_MAX_FILES,
                        max_uncompressed_bytes: int = DEFAULT_MAX_BYTES,
                        parser=None, resume_state=None, on_progress=None, member_order="filename") -> dict:
    """Scan ZIP metadata then only bounded XML members; skip oversized members.

    A partial scan reports complete=False. Missing records in a partial scan
    must never be interpreted as employers absent from the publication.
    """
    if member_order not in ("filename", "spread"):
        raise ValueError("Недопустимый порядок обхода XML.")
    if not cohort or len(cohort) > MAX_TARGETS or any(re.fullmatch(r'\d{10}', x) is None for x in cohort):
        raise ValueError('Недопустимый набор ИНН.')
    if max_files < 1 or max_uncompressed_bytes < 1:
        raise ValueError('Ограничения сканирования должны быть положительными.')
    if parser is None:
        # Delay DB-backed import until actual scan; unit tests stay DB-free.
        from services.fns_auto_service import _rows_from_xml
        parser = _rows_from_xml
    members = sorted((m for m in archive.infolist() if m.filename.lower().endswith('.xml') and not m.is_dir()),
                     key=(lambda m: (sha256(m.filename.encode("utf-8")).hexdigest(), m.filename))
                        if member_order == "spread" else (lambda m: m.filename))
    saved = resume_state or {}
    processed = set(saved.get('processed_members', []))
    # This state is accepted only after the caller validates source and cohort identity.
    found: dict[str, dict] = dict(saved.get('found_rows', {}))
    examined = int(saved.get('examined', 0))
    invalid_documents = int(saved.get('invalid_documents', 0))
    oversized_files = int(saved.get('oversized_files', 0))
    bytes_read = int(saved.get('bytes_read', 0))
    stopped_by_limit = False
    for member in members:
        if member.filename in processed:
            continue
        if len(found) == len(cohort):
            # All target INNs have been found, so remaining XML need not be read.
            break
        if examined >= max_files or bytes_read + member.file_size > max_uncompressed_bytes:
            stopped_by_limit = True
            break
        if member.file_size <= 0 or member.file_size > MAX_XML_BYTES:
            oversized_files += 1
            processed.add(member.filename)
            if on_progress:
                on_progress(dict(processed_members=sorted(processed),found_rows=found,
                    examined=examined, invalid_documents=invalid_documents,
                    oversized_files=oversized_files,bytes_read=bytes_read))
            # An oversized source member may contain a target INN, so this
            # remains an incomplete scan for absence/provenance conclusions.
            continue
        data = archive.read(member.filename)
        examined += 1
        if len(data) > MAX_XML_BYTES:
            raise ValueError('Длина распакованного XML превысила лимит.')
        bytes_read += len(data)
        rows, rejected = parser(data, snapshot)
        invalid_documents += rejected
        for row in rows:
            if row['inn'] not in cohort:
                continue
            prev = found.get(row['inn'])
            if prev is not None and prev['employee_count'] != row['employee_count']:
                raise ValueError(f'Противоречивые значения численности для ИНН {row["inn"]}.')
            if prev is None:
                found[row['inn']] = {**row, 'snapshot_date': snapshot.isoformat(),
                                     'source_member': member.filename,
                                     'source_member_sha256': sha256(data).hexdigest(),
                                     # Source-level publication remains to be verified
                                     'features_verified_prior': False}
        processed.add(member.filename)
        if on_progress:
            on_progress(dict(processed_members=sorted(processed),found_rows=found,
                examined=examined,invalid_documents=invalid_documents,
                oversized_files=oversized_files,bytes_read=bytes_read))
    complete = not stopped_by_limit and oversized_files == 0 and len(processed) == len(members)
    # Full archive coverage is not required if every cohort entity was found.
    exact_cohort_found = len(found) == len(cohort)
    return {'snapshot_date':snapshot.isoformat(), 'reporting_year':snapshot.year-1 if snapshot.month>=7 else snapshot.year-2,
            'requested':len(cohort),'found':len(found), 'missing_in_scanned_xml':len(cohort)-len(found),
            'all_targets_found':exact_cohort_found,'complete_scan':complete or exact_cohort_found,
            'xml_members_total':len(members),'xml_members_read':examined,
            'member_order':member_order,
            'skipped_oversized_members':oversized_files,'invalid_documents':invalid_documents,
            'uncompressed_bytes_read':bytes_read,'limited':stopped_by_limit,
            'observations':list(found.values()),
            'note':'Отсутствие ИНН подтверждается только при полном проходе всех XML. Дата файла сама по себе не доказывает время доступности каждого признака.'}


def merge_cohort_reports(reports: list[dict]) -> dict:
    """Build a panel without treating different publications of one year as new years."""
    by_key: dict[tuple[str,int],list[dict]] = defaultdict(list)
    for report in reports:
        year=report['reporting_year']
        for record in report['observations']:
            by_key[(record['inn'],year)].append(record)
    conflicts=[]
    observations=[]
    duplicate_publications=0
    for (inn, year), group in sorted(by_key.items()):
        duplicate_publications += len(group)-1
        if len({row['employee_count'] for row in group})>1:
            conflicts.append({'inn':inn,'year':year})
            continue
        row=min(group,key=lambda x:x['snapshot_date'])
        observations.append({**row, 'employee_year':year})
    coverage=defaultdict(set)
    for row in observations:
        coverage[row['inn']].add(row['employee_year'])
    return {'observations':observations,'distinct_reporting_years':sorted({r['employee_year'] for r in observations}),
            'distinct_inns':len(coverage), 'inns_with_three_or_more_years':sum(len(ys)>=3 for ys in coverage.values()),
            'duplicate_publications_ignored':duplicate_publications,'conflicting_years_excluded':conflicts,
            'complete_publications':sum(r['complete_scan'] for r in reports),
            'publications':len(reports)}
