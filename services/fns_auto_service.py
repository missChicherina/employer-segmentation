"""Controlled sample import from the official FNS SME open-data publication.

The public archive contains millions of records. This service deliberately imports
only a capped, nonrepresentative selection of legal entities from ZIP members.
"""
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import re
import xml.etree.ElementTree as ET

from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import ImportBatch
from import_service import save_import, validate_row

PASSPORT_URL = "https://www.nalog.gov.ru/opendata/7707329152-rsmp/"
FILE_PREFIX = "https://file.nalog.ru/opendata/7707329152-rsmp/"
ARCHIVE_PATTERN = re.compile(r"^data-(\d{8})-structure-(\d{8})\.zip$")
MAX_METADATA_BYTES = 1_000_000
MAX_XML_BYTES = 12 * 1024 * 1024
MAX_MEMBERS = 36
MAX_REQUESTED = 1000
CATEGORIES = {"1": "MICRO", "2": "SMALL", "3": "MEDIUM"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("Источник ФНС перенаправил запрос. Автоматический переход запрещен.")


class SourceLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def _read_passport():
    request = Request(PASSPORT_URL, headers={"User-Agent": "EmployerSegmentationVKR/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=20) as response:
        if response.status != 200:
            raise ValueError("Паспорт набора ФНС временно недоступен.")
        raw = response.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise ValueError("Страница паспорта набора ФНС превышает допустимый размер.")
    parser = SourceLinks()
    parser.feed(raw.decode("utf-8", errors="replace"))
    return parser.hrefs


def _archive_candidates(hrefs):
    found = []
    for href in hrefs:
        # The passport also publishes prior releases as bare relative filenames.
        if ARCHIVE_PATTERN.fullmatch(href):
            url = FILE_PREFIX + href
        elif href.startswith("/opendata/7707329152-rsmp/"):
            url = "https://file.nalog.ru" + href
        else:
            url = href
        parsed = urlsplit(url)
        # Fixed official path, no query, fragments, credentials or alternate domains.
        if parsed.scheme != "https" or parsed.netloc != "file.nalog.ru" or parsed.query or parsed.fragment:
            continue
        if not parsed.path.startswith("/opendata/7707329152-rsmp/"):
            continue
        filename = PurePosixPath(parsed.path).name
        match = ARCHIVE_PATTERN.fullmatch(filename)
        if not match:
            continue
        try:
            snapshot = datetime.strptime(match.group(1), "%d%m%Y").date()
        except ValueError:
            continue
        found.append((snapshot, filename, FILE_PREFIX + filename))
    return sorted(set(found), key=lambda row: row[0], reverse=True)


def latest_publication():
    candidates = _archive_candidates(_read_passport())
    if not candidates:
        raise ValueError("На официальной странице ФНС не найдена ссылка на архив реестра МСП.")
    snapshot, filename, url = candidates[0]
    return {"snapshot_date": snapshot.isoformat(), "filename": filename,
            "download_url": url, "passport_url": PASSPORT_URL,
            "sample_only": True, "limit_max": MAX_REQUESTED,
            "description": "Импорт ограниченной выборки юридических лиц из официального ZIP/XML; это не полный реестр и не случайная репрезентативная выборка."}


def _local_name(node):
    return node.tag.rsplit("}", 1)[-1]


def _child(node, name):
    for child in node:
        if _local_name(child) == name:
            return child
    return None


def _employee_year(snapshot):
    # FNS publication: Jan-Jun holds the year before previous; Jul-Dec holds previous.
    return snapshot.year - (2 if snapshot.month <= 6 else 1)


def _rows_from_xml(blob, snapshot):
    if len(blob) > MAX_XML_BYTES or b"<!DOCTYPE" in blob.upper() or b"<!ENTITY" in blob.upper():
        raise ValueError("XML превышает ограничение или содержит запрещенные определения сущностей.")
    try:
        root = ET.fromstring(blob)
    except ET.ParseError as exc:
        raise ValueError("Некорректный XML внутри архива ФНС.") from exc
    rows = []
    rejected = 0
    for doc in root.iter():
        if _local_name(doc) != "Документ":
            continue
        org = _child(doc, "ОргВклМСП")
        if org is None:  # Individual entrepreneurs are not supported by the current Employer table.
            continue
        try:
            date_raw = doc.attrib["ДатаСост"]
            doc_date = datetime.strptime(date_raw, "%d.%m.%Y").date()
            if doc_date != snapshot:
                raise ValueError("Дата записи расходится с датой опубликованного архива.")
            category = CATEGORIES[doc.attrib["КатСубМСП"]]
            headcount = doc.attrib.get("ССЧР", "").strip()
            loc = _child(doc, "СведМН")
            okved_container = _child(doc, "СвОКВЭД")
            main_okved = _child(okved_container, "СвОКВЭДОсн") if okved_container is not None else None
            row = {
                "inn": org.attrib["ИННЮЛ"], "name": org.attrib["НаимОрг"],
                "ogrn": org.attrib.get("ОГРН", ""), "sme_category": category,
                "employee_count": headcount,
                "employee_year": str(_employee_year(snapshot)) if headcount else "",
                "okved_code": main_okved.attrib.get("КодОКВЭД", "") if main_okved is not None else "",
                "region_code": loc.attrib.get("КодРегион", "") if loc is not None else "",
                "registration_date": "", "annual_income": "", "income_year": "",
            }
            rows.append(validate_row(row, snapshot))
        except (ValueError, KeyError, TypeError):
            rejected += 1
    return rows, rejected


def _get_remotezip():
    try:
        from remotezip import RemoteZip
    except ImportError as exc:
        raise ValueError("Для импорта ZIP ФНС установи зависимость: python -m pip install remotezip") from exc
    return RemoteZip


def _collect_sample(url, snapshot, limit):
    RemoteZip = _get_remotezip()
    records = []
    seen = set()
    examined = 0
    rejected = 0
    with RemoteZip(url, timeout=45) as archive:
        members = [x for x in archive.infolist()
                   if x.filename.lower().endswith(".xml") and 0 < x.file_size <= MAX_XML_BYTES]
        if not members:
            raise ValueError("В архиве нет XML подходящего размера.")
        # Deterministic selection of XML members, not a representative sampling design.
        members.sort(key=lambda item: sha256(item.filename.encode("utf-8")).hexdigest())
        for member in members[:MAX_MEMBERS]:
            examined += 1
            blob = archive.read(member.filename)
            if len(blob) > MAX_XML_BYTES:
                raise ValueError("Размер XML превышает допустимый предел.")
            rows, invalid = _rows_from_xml(blob, snapshot)
            rejected += invalid
            for row in rows:
                if row["inn"] not in seen:
                    seen.add(row["inn"])
                    records.append(row)
                    if len(records) >= limit:
                        break
            if len(records) >= limit:
                break
    if not records:
        raise ValueError("В выбранных XML-файлах не найдены корректные юридические лица.")
    return records, {"xml_members_read": examined, "invalid_records": rejected,
                     "truncated_to_limit": len(records) >= limit}


def import_latest_sample(limit=500, expected_snapshot=None):
    if type(limit) is not int or limit < 1 or limit > MAX_REQUESTED:
        raise ValueError("Размер выборки должен быть от 1 до 1000 организаций.")
    source = latest_publication()
    snapshot = date.fromisoformat(source["snapshot_date"])
    if expected_snapshot != source["snapshot_date"]:
        raise ValueError("Сначала проверь актуальный источник ФНС. Дата публикации изменилась или не подтверждена.")
    name = f"FNS_{snapshot:%Y%m%d}_{limit}_{source['filename']}"
    if len(name) > 200:
        raise ValueError("Недопустимое имя опубликованного архива.")
    with Session(engine) as session:
        previous = session.scalar(select(ImportBatch.batch_id).where(
            ImportBatch.source_name == name, ImportBatch.snapshot_date == snapshot,
            ImportBatch.status == "COMPLETED"))
        if previous is not None:
            raise FileExistsError(f"Такая выборка этого среза уже загружена (№ {previous}).")
    records, diagnostics = _collect_sample(source["download_url"], snapshot, limit)
    result = save_import(records, name, snapshot)
    return {**result, "source_url": source["download_url"], "source_snapshot_date": source["snapshot_date"],
            "sample_only": True, "selection_method": "deterministic_zip_member_subset",
            "requested_limit": limit, **diagnostics}
