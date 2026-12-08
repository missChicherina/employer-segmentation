"""Extract an auditable anchor cohort from an official FNS SME ZIP.

Run from project root:
  .\\.venv\\Scripts\\python.exe scripts\\build_fns_anchor_2024.py

Reads a bounded number of XML entries by HTTP range; does NOT download full ZIP,
write to PostgreSQL, or claim a full archive scan. Uses the project's existing
archive catalog, XML parser, and retrying ZIP transport.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

# Supports invocation as `python scripts/build_fns_anchor_2024.py`.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_fns_cohort import choose_archives
from services.fns_auto_service import _archive_candidates, _read_passport, _rows_from_xml
from services.fns_scan_transport import RetryRemoteZip

MAX_XML_BYTES = 12 * 1024 * 1024
FIELDS = (
    "inn", "name", "employee_count", "employee_year", "sme_category",
    "region_code", "okved_code", "snapshot_date", "source_url",
    "source_member", "source_member_sha256",
)


def atomic_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def valid_inn(inn: str) -> bool:
    if re.fullmatch(r"\d{10}", inn) is None:
        return False
    digits = [int(x) for x in inn]
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    return (sum(a * b for a, b in zip(digits[:9], weights)) % 11) % 10 == digits[9]


def choose_official_archive(year: int):
    publications = _archive_candidates(_read_passport())
    selected = choose_archives(publications, [year])
    if len(selected) != 1:
        raise RuntimeError(f"В официальном каталоге не найдена публикация для отчетного {year} года.")
    snapshot, url = selected[0]
    if snapshot.year != year + 1 or snapshot.month < 7 or not url.startswith(
        "https://file.nalog.ru/opendata/7707329152-rsmp/"
    ):
        raise RuntimeError("Получена неожиданная дата или URL публикации. Операция остановлена.")
    return snapshot, url


def positive_count(value) -> int | None:
    try:
        result = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return result if result > 0 else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Формирование опорной группы из официальной публикации ФНС")
    ap.add_argument("--year", type=int, default=2024, help="Отчетный год")
    ap.add_argument("--target", type=int, default=1000, help="Число организаций с положительной численностью")
    ap.add_argument("--max-files", type=int, default=150, help="Максимум прочитанных XML в этой операции")
    ap.add_argument("--max-bytes", type=int, default=1_000_000_000, help="Лимит распакованных байтов")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--checkpoint-every", type=int, default=10)
    ap.add_argument("--output", type=Path, default=Path("data/fns_anchor_2024"))
    args = ap.parse_args(argv)
    if args.target < 1 or args.target > 1000:
        ap.error("Для совместимости с текущей моделью когорты target должен быть от 1 до 1000.")
    if any(v < 1 for v in (args.max_files, args.max_bytes, args.attempts, args.timeout, args.checkpoint_every)):
        ap.error("Числовые ограничения должны быть положительными.")
    if not (2016 <= args.year < datetime.today().year):
        ap.error("Отчетный год не соответствует доступному периоду публикаций.")

    snapshot, url = choose_official_archive(args.year)
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "anchor_checkpoint.json"
    identity = {"reporting_year": args.year, "snapshot_date": snapshot.isoformat(), "source_url": url,
                "selection": "sha256(filename) order, positive headcount, validated 10-digit INN"}
    if checkpoint_path.exists():
        saved = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if saved.get("identity") != identity:
            raise RuntimeError("Контрольная точка другого источника или года. Выберите отдельный --output.")
        found = saved.get("found", {})
        processed = set(saved.get("processed_members", []))
        examined = int(saved.get("examined", 0))
        bytes_read = int(saved.get("bytes_read", 0))
        rejected = int(saved.get("rejected", 0))
        skipped_oversized = int(saved.get("skipped_oversized", 0))
    else:
        found, processed = {}, set()
        examined = bytes_read = rejected = skipped_oversized = 0

    def save():
        atomic_json(checkpoint_path, {"identity": identity, "found": found,
                    "processed_members": sorted(processed), "examined": examined,
                    "bytes_read": bytes_read, "rejected": rejected,
                    "skipped_oversized": skipped_oversized})

    print(f"Источник: {url}", flush=True)
    print(f"Отчетный год: {args.year}; публикация: {snapshot}; ранее прочитано XML: {examined}; работодателей: {len(found)}", flush=True)
    try:
        with RetryRemoteZip(url, timeout=args.timeout, attempts=args.attempts) as archive:
            members = sorted(
                (m for m in archive.infolist() if m.filename.lower().endswith(".xml") and not m.is_dir()),
                key=lambda m: sha256(m.filename.encode("utf-8")).hexdigest(),
            )
            for member in members:
                if len(found) >= args.target or examined >= args.max_files:
                    break
                if member.filename in processed:
                    continue
                if member.file_size <= 0 or member.file_size > MAX_XML_BYTES:
                    skipped_oversized += 1
                    processed.add(member.filename)
                    continue
                if bytes_read + member.file_size > args.max_bytes:
                    print("Достигнут лимит распакованных байтов.", flush=True)
                    break
                blob = archive.read(member.filename)
                if len(blob) > MAX_XML_BYTES:
                    raise RuntimeError("Длина XML превышает лимит.")
                rows, rejected_in_member = _rows_from_xml(blob, snapshot)
                rejected += rejected_in_member
                examined += 1
                bytes_read += len(blob)
                digest = sha256(blob).hexdigest()
                for row in rows:
                    inn = str(row.get("inn", "")).strip()
                    headcount = positive_count(row.get("employee_count"))
                    if (inn in found or not valid_inn(inn) or headcount is None or
                        str(row.get("employee_year", "")) != str(args.year)):
                        continue
                    found[inn] = {field: row.get(field, "") for field in FIELDS}
                    found[inn].update({"inn": inn, "employee_count": headcount,
                                       "employee_year": args.year,
                                       "snapshot_date": snapshot.isoformat(), "source_url": url,
                                       "source_member": member.filename,
                                       "source_member_sha256": digest})
                    if len(found) >= args.target:
                        break
                processed.add(member.filename)
                if examined % args.checkpoint_every == 0:
                    save()
                    print(f"XML: {examined}; работодателей с численностью: {len(found)}; отклонено строк: {rejected}", flush=True)
    finally:
        save()

    records = [found[inn] for inn in sorted(found)][:args.target]
    with (output / "anchor_employers.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    (output / "inns.txt").write_text("\n".join(record["inn"] for record in records) + ("\n" if records else ""), encoding="utf-8")
    manifest = {
        **identity, "target": args.target, "found": len(records),
        "xml_members_read": examined, "xml_members_total": len(members),
        "uncompressed_bytes_read": bytes_read, "rejected_records": rejected,
        "skipped_oversized_members": skipped_oversized,
        "full_archive_scanned": len(processed) == len(members) and skipped_oversized == 0,
        "sampling_note": "Отбор по хэшу имени XML и наличию положительной численности. Не репрезентативная случайная выборка. Нахождение записи подтверждает ее присутствие только в указанных XML публикации.",
        "training_approved": False,
    }
    atomic_json(output / "provenance.json", manifest)
    print(f"ГОТОВО. Найдено {len(records)} из {args.target}. XML прочитано: {examined} из {len(members)}.", flush=True)
    print(f"Файлы: {output / 'anchor_employers.csv'}, {output / 'inns.txt'}, {output / 'provenance.json'}", flush=True)
    if not records:
        print("ПРЕДУПРЕЖДЕНИЕ: ни одной записи не найдено; нужна диагностика парсера или источника.", flush=True)


if __name__ == "__main__":
    main()
