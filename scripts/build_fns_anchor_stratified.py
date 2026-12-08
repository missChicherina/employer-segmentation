"""Supplementary, stratified research cohort from an official FNS SME ZIP.

Does not modify the existing anchor, PostgreSQL, or claim statistical
representativeness. It deliberately oversamples S2/S3, excluding INNs from a
prior anchor. Results must remain separately identified in thesis reporting.

Run from the project root:
  .\\.venv\\Scripts\\python.exe -m scripts.build_fns_anchor_stratified \
      --year 2024 --exclude-file data/fns_anchor_2024/inns.txt \
      --s1 250 --s2 500 --s3 250 \
      --max-files 150 --output data/fns_anchor_2024_stratified
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

MAX_XML_BYTES = 12 * 1024 * 1024
FIELDNAMES = (
    "inn", "name", "employee_count", "employee_year", "sme_category",
    "region_code", "okved_code", "snapshot_date", "source_url",
    "source_member", "source_member_sha256", "research_segment",
)
SEGMENTS = ("S1", "S2", "S3")


def valid_inn(value: str) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"\d{10}", value) is None:
        return False
    digits = [int(x) for x in value]
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    return (sum(a * b for a, b in zip(digits[:9], weights)) % 11) % 10 == digits[9]


def segment_count(value) -> str | None:
    try:
        count = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    if count <= 0:
        return None
    if count <= 15:
        return "S1"
    if count <= 50:
        return "S2"
    return "S3"


def selected_counts(selected: dict[str, dict]) -> dict[str, int]:
    return {seg: sum(rec["research_segment"] == seg for rec in selected.values())
            for seg in SEGMENTS}


def fulfilled(selected: dict[str, dict], quotas: dict[str, int]) -> bool:
    counts = selected_counts(selected)
    return all(counts[seg] >= quotas[seg] for seg in SEGMENTS)


def ingest_records(rows: list[dict], *, year: int, snapshot: str, url: str,
                   member: str, digest: str, quotas: dict[str, int],
                   excluded: set[str], selected: dict[str, dict],
                   conflicts: set[str]) -> None:
    """Deterministic within-file ordering; only positive headcount accepted.

    Conflicting records for a previously selected INN are removed and tracked.
    This is still a purposive sample, not a random representative sample.
    """
    counts = selected_counts(selected)
    for row in sorted(rows, key=lambda x: sha256(str(x.get("inn", "")).encode()).digest()):
        inn = str(row.get("inn", "")).strip()
        if inn in excluded or inn in conflicts or not valid_inn(inn):
            continue
        band = segment_count(row.get("employee_count"))
        if band is None or str(row.get("employee_year", "")) != str(year):
            continue
        count = int(str(row["employee_count"]).strip())
        current = selected.get(inn)
        if current is not None:
            if int(current["employee_count"]) != count:
                conflicts.add(inn)
                counts[current["research_segment"]] -= 1
                del selected[inn]
            continue
        if counts[band] >= quotas[band]:
            continue
        selected[inn] = {
            key: row.get(key, "") for key in FIELDNAMES
        }
        selected[inn].update({
            "inn": inn, "employee_count": count, "employee_year": year,
            "snapshot_date": snapshot, "source_url": url,
            "source_member": member, "source_member_sha256": digest,
            "research_segment": band,
        })
        counts[band] += 1


def read_exclusions(path: Path) -> set[str]:
    if not path.is_file():
        raise ValueError(f"Не найден исходный список для исключения: {path}")
    lines = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()
             if line.strip()]
    if not lines or any(not valid_inn(inn) for inn in lines):
        raise ValueError("Список исключений пуст или содержит некорректные ИНН.")
    if len(set(lines)) != len(lines):
        raise ValueError("Список исключений содержит повторные ИНН.")
    return set(lines)


def write_json_atomic(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def write_outputs(output: Path, selected: dict[str, dict], identity: dict,
                  *, total_members: int, processed: set[str], examined: int,
                  bytes_read: int, rejected: int, oversized: int,
                  conflicts: set[str], stopped_reason: str) -> None:
    records = [selected[key] for key in sorted(selected)]
    with (output / "anchor_employers.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(records)
    (output / "inns.txt").write_text(
        "\n".join(record["inn"] for record in records) + ("\n" if records else ""),
        encoding="utf-8",
    )
    counts = selected_counts(selected)
    quotas = identity["quotas"]
    manifest = {
        **identity, "found": len(selected), "by_segment": counts,
        "quotas_met": fulfilled(selected, quotas),
        "xml_members_total": total_members, "xml_members_read": examined,
        "xml_members_processed": len(processed), "invalid_records": rejected,
        "skipped_oversized_members": oversized, "uncompressed_bytes_read": bytes_read,
        "conflicting_inns_excluded": sorted(conflicts),
        "full_archive_scanned": len(processed) == total_members and oversized == 0,
        "scan_stopped_reason": stopped_reason,
        "sample_design": "Purposive fixed-quota sample from a deterministic order of ZIP members. "
                         "S2 and S3 oversampled; excludes the original anchor. "
                         "Not representative of the population or of transition rates.",
        "training_approved": False,
    }
    write_json_atomic(output / "provenance.json", manifest)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Дополнительная стратифицированная группа ФНС")
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--exclude-file", type=Path, required=True)
    parser.add_argument("--s1", type=int, default=250)
    parser.add_argument("--s2", type=int, default=500)
    parser.add_argument("--s3", type=int, default=250)
    parser.add_argument("--max-files", type=int, default=150)
    parser.add_argument("--max-bytes", type=int, default=2_000_000_000)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--checkpoint-every", type=int, default=10)
    parser.add_argument("--output", type=Path, default=Path("data/fns_anchor_2024_stratified"))
    args = parser.parse_args(argv)
    quotas = {"S1": args.s1, "S2": args.s2, "S3": args.s3}
    if (any(n < 0 for n in quotas.values()) or sum(quotas.values()) < 1
            or sum(quotas.values()) > 1000):
        parser.error("Квоты должны быть неотрицательными, суммарно от 1 до 1000.")
    if any(n < 1 for n in (args.max_files, args.max_bytes, args.attempts,
                            args.timeout, args.checkpoint_every)):
        parser.error("Ограничения обработки должны быть положительными.")
    if not 2016 <= args.year < datetime.today().year:
        parser.error("Недопустимый отчетный год.")

    excluded = read_exclusions(args.exclude_file)
    # Delayed imports avoid database configuration at import time in unit tests.
    from scripts.build_fns_anchor_2024 import choose_official_archive
    from services.fns_auto_service import _rows_from_xml
    from services.fns_scan_transport import RetryRemoteZip

    snapshot, url = choose_official_archive(args.year)
    identity = {
        "reporting_year": args.year, "snapshot_date": snapshot.isoformat(),
        "source_url": url, "quotas": quotas,
        "excluded_inns_count": len(excluded),
        "excluded_inns_sha256": sha256("\n".join(sorted(excluded)).encode("utf-8")).hexdigest(),
        "method": "stratified_anchor_v1_sha256_member_and_inn_order",
    }
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    checkpoint = output / "anchor_checkpoint.json"
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        if saved.get("identity") != identity:
            raise ValueError("Контрольная точка другого источника или группы. Укажите новый --output.")
        selected = dict(saved["selected"])
        processed = set(saved["processed_members"])
        examined = int(saved["examined"])
        bytes_read = int(saved["bytes_read"])
        rejected = int(saved["rejected"])
        oversized = int(saved["oversized"])
        conflicts = set(saved.get("conflicts", []))
    else:
        selected, processed, conflicts = {}, set(), set()
        examined = bytes_read = rejected = oversized = 0

    def save():
        write_json_atomic(checkpoint, {
            "identity": identity, "selected": selected,
            "processed_members": sorted(processed),
            "examined": examined, "bytes_read": bytes_read,
            "rejected": rejected, "oversized": oversized,
            "conflicts": sorted(conflicts),
        })

    print(f"Источник: {url}", flush=True)
    print(f"Отчетный год: {args.year}; исключено ИНН старой группы: {len(excluded)}", flush=True)
    print(f"Возобновление: {examined} XML; найдено: {selected_counts(selected)}", flush=True)
    total_members = 0
    stopped_reason = "archive_end"
    try:
        with RetryRemoteZip(url, timeout=args.timeout, attempts=args.attempts) as archive:
            members = sorted(
                (m for m in archive.infolist() if m.filename.lower().endswith(".xml") and not m.is_dir()),
                key=lambda m: sha256(m.filename.encode("utf-8")).hexdigest(),
            )
            total_members = len(members)
            if not total_members:
                raise ValueError("В архиве отсутствуют XML.")
            for member in members:
                if fulfilled(selected, quotas):
                    stopped_reason = "quotas_met"
                    break
                if member.filename in processed:
                    continue
                if examined >= args.max_files:
                    stopped_reason = "max_files"
                    break
                if member.file_size <= 0 or member.file_size > MAX_XML_BYTES:
                    oversized += 1
                    processed.add(member.filename)
                    continue
                if bytes_read + member.file_size > args.max_bytes:
                    stopped_reason = "max_bytes"
                    break
                blob = archive.read(member.filename)
                if len(blob) > MAX_XML_BYTES:
                    raise ValueError("Распакованный XML превышает ограничение.")
                rows, rejected_in_member = _rows_from_xml(blob, snapshot)
                digest = sha256(blob).hexdigest()
                ingest_records(rows, year=args.year, snapshot=snapshot.isoformat(),
                               url=url, member=member.filename, digest=digest,
                               quotas=quotas, excluded=excluded,
                               selected=selected, conflicts=conflicts)
                examined += 1
                rejected += rejected_in_member
                bytes_read += len(blob)
                processed.add(member.filename)
                if examined % args.checkpoint_every == 0:
                    save()
                if examined % 25 == 0:
                    print(f"  Прочитано XML: {examined}; найдено: {selected_counts(selected)}", flush=True)
    finally:
        save()
    write_outputs(output, selected, identity,
                  total_members=total_members, processed=processed,
                  examined=examined, bytes_read=bytes_read, rejected=rejected,
                  oversized=oversized, conflicts=conflicts,
                  stopped_reason=stopped_reason)
    counts = selected_counts(selected)
    print(f"ГОТОВО. Найдено: {counts}; XML: {examined}/{total_members}; причина остановки: {stopped_reason}", flush=True)
    print(f"Результаты: {output / 'anchor_employers.csv'}, {output / 'inns.txt'}, {output / 'provenance.json'}", flush=True)
    if not fulfilled(selected, quotas):
        print("Квоты еще не достигнуты. Повторный запуск с увеличенным --max-files продолжит обработку.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
