"""Install immutable, independently versioned literature-analysis packs.

The reference registry is deliberately separate from project Measurements.
No unit conversion, mineral species determination, Fe partitioning, or
normalization is performed here. Only explicitly reported observations can
be projected. Every original value/locator remains available on the row.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from contextlib import closing, contextmanager, nullcontext
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile
from urllib.parse import urlparse

from .analyte_dictionary import (COMPONENTS, DICTIONARY_VERSION, ELEMENTS, recognize_analyte, UNIT_PATTERNS,
                                 ADDITIONAL_REPORTED_OXIDES, ADDITIONAL_RAW_OXIDE_UNITS, exact_additional_oxide_header)
from .import_preview import ImportCommandError
from .plot_data import _binary_coordinates, _ternary_coordinates, query_plot_data
from .trace_patterns import PATTERN_ORDERS, normalized_pattern_value, pattern_coordinates
from .reference_discovery_groups import (
    DISCOVERY_VOCABULARY_VERSION, MINERAL_CLASSES, UNCLASSIFIED,
    discovery_classification, phases_for_discovery,
)

SCHEMA_VERSION = 1
MAX_LINE = 4 * 1024 * 1024
MAX_DATA_BYTES = 1024**3
MAX_RESPONSE_BYTES = 24 * 1024**2
_VERIFIED = OrderedDict()
_COUNT_CACHE = OrderedDict()
MAX_VERIFIED_CACHE = 128
MAX_VERIFIED_CACHE_BYTES = 8 * 1024**2
MAX_COUNT_CACHE = 1024
MAX_COUNT_KEY_BYTES = 8 * 1024
MAX_OVERLAY = 2000
MAX_PAGE = 1000
MAX_DATASETS = 20
MAX_AXES = 8
MAX_FACET_DATASETS = 100
MAX_FACET_VALUES = 100
DISCOVERY_FIELDS = ("mineral_class", "canonical_group")
FACET_FIELDS = ("domain", "observation_kind", "phase", "phase_group", "phase_original",
                "rock", "region", "method", "reference_doi", *DISCOVERY_FIELDS)
DATASET_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,127}")
DIGEST = re.compile(r"[0-9a-f]{64}")
GROUPED_NUMBER = re.compile(r"[+-]?\d{1,3}(?:[\u2009\u202f\u00a0]\d{3})+(?:[.,]\d+)?")
NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?")
UNITS = {unit for unit, _ in UNIT_PATTERNS}
QUALIFIERS = {None, "below_detection_limit", "missing", "not_applicable", "unresolved"}
KINDS = {"measured", "aggregate", "source_derived", "unknown"}
DOMAINS = {"mineral", "whole-rock"}
FE_FORMS = {"FeO", "Fe2O3", "FeOt", "Fe2O3t", "Fe"}
FE_ALIASES = {"total_as_FeO": "FeOt", "total_as_Fe2O3": "Fe2O3t", "Fe_total": "Fe"}
MANIFEST_REQUIRED = {"schema_version", "dataset_id", "version", "title", "source_url", "license",
                     "license_url", "citation", "data_sha256", "redistributable"}
MANIFEST_OPTIONAL = {"doi", "source_metadata", "raw_sha256", "raw_filename", "phase_vocabulary"}
REC_REQUIRED = {"source_record_id", "source_locator", "phase_original", "phase", "measurements"}
REC_OPTIONAL = {"phase_group", "phase_status", "phase_vocabulary", "rock", "region", "sample",
                "method", "reference_doi", "reference_citation", "domain", "observation_kind",
                "source_metadata", "origin_record_id", "origin_reference_doi", "measurement_set"}
FILTERS = {"phase", "phase_original", "phase_group", "rock", "region", "sample", "method",
           "reference_doi", "observation_kind", "domain", "source_record_id", *DISCOVERY_FIELDS}
MEAS_REQUIRED = {"field", "unit", "raw_token", "value", "qualifier", "source_cell", "source_header"}
MEAS_OPTIONAL = {"detection_limit", "reported_fe_form", "source_metadata", "value_kind", "method",
                 "measurement_set", "uncertainty", "uncertainty_kind", "standard", "age_ma",
                 "correction_method"}
SQL_SCHEMA = """
CREATE TABLE pack (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    manifest_json TEXT NOT NULL,
    dictionary_version TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    content_sha256 TEXT NOT NULL
);
CREATE TABLE raw_source (singleton INTEGER PRIMARY KEY CHECK(singleton=1), content BLOB NOT NULL);
CREATE TABLE reference_analysis (
    id INTEGER PRIMARY KEY,
    source_record_id TEXT NOT NULL UNIQUE,
    domain TEXT NOT NULL,
    observation_kind TEXT NOT NULL,
    phase TEXT,
    phase_original TEXT,
    phase_group TEXT,
    rock TEXT,
    region TEXT,
    sample TEXT,
    method TEXT,
    reference_doi TEXT,
    record_json TEXT NOT NULL,
    source_line BLOB NOT NULL
);
CREATE TABLE reference_measurement (
    analysis_id INTEGER NOT NULL REFERENCES reference_analysis(id),
    ordinal INTEGER NOT NULL,
    field TEXT NOT NULL,
    unit TEXT NOT NULL,
    value REAL,
    qualifier TEXT,
    value_kind TEXT NOT NULL,
    reported_fe_form TEXT,
    method TEXT,
    measurement_set TEXT,
    PRIMARY KEY (analysis_id, ordinal)
);
"""
SQL_INDEX_STATEMENTS = (
    'CREATE INDEX phase_filter ON reference_analysis(domain, observation_kind, phase, id);',
    'CREATE INDEX phase_standalone_filter ON reference_analysis(phase, id);',
    'CREATE INDEX phase_original_standalone_filter ON reference_analysis(phase_original, id);',
    'CREATE INDEX group_filter ON reference_analysis(domain, observation_kind, phase_group, id);',
    'CREATE INDEX region_filter ON reference_analysis(region);',
    'CREATE INDEX rock_filter ON reference_analysis(rock);',
    'CREATE INDEX method_filter ON reference_analysis(method);',
    'CREATE INDEX reference_doi_filter ON reference_analysis(reference_doi);',
    'CREATE INDEX measurement_axis ON reference_measurement(analysis_id, field, unit);',
    'CREATE INDEX field_unit ON reference_measurement(field, unit, analysis_id);',
    'CREATE INDEX scope_order_filter ON reference_analysis(domain, observation_kind, id);',
)


@lru_cache(maxsize=1024)
def _discovery_keys(phase, domain):
    # This versioned browsing classification uses only the source phase label;
    # neither composition nor formula models are involved.
    info = discovery_classification(phase, domain=domain)
    return info["mineral_class"], info["canonical_group"]


def _reference_field(field):
    if field == "mineral_class":
        return "petrolab_discovery_class(a.phase,a.domain)"
    if field == "canonical_group":
        return "petrolab_discovery_group(a.phase,a.domain)"
    if field not in FILTERS:
        raise ValueError("unknown reference filter field")
    return "a." + field


def _validate_discovery_filters(filters):
    cls = filters.get("mineral_class")
    group = filters.get("canonical_group")
    if cls is not None and cls != UNCLASSIFIED and cls not in MINERAL_CLASSES:
        raise ValueError("unknown discovery mineral class")
    if group is not None and group != UNCLASSIFIED:
        phases_for_discovery(canonical_group=group)  # validates exact group
    # Incompatible class/group or phase/group filters are intersections with
    # zero records; never silently repaired by altering the phase filter.


def _reference_filter_conditions(filters):
    return [f"{_reference_field(field)}=?" for field in sorted(filters)], [filters[k] for k in sorted(filters)]


def _fail(code, message, **details):
    raise ImportCommandError(code, message, details)


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _hash_json(obj):
    return sha256(_json(obj).encode("utf-8")).hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key}")
        result[key] = value
    return result


def _parse(data):
    return json.loads(data, object_pairs_hook=_unique_pairs, parse_constant=lambda x: _bad_number(x))


def _bad_number(value):
    raise ValueError(f"non-finite JSON value {value}")


def _obj(value, required, optional=()):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
        raise ValueError("unexpected or missing object fields")
    return value


def _str(value, *, optional=False, empty=False, limit=40000):
    if optional and value is None:
        return None
    if not isinstance(value, str) or len(value) > limit or "\x00" in value or (not empty and not value.strip()):
        raise ValueError("invalid string")
    return value


def _num(value, *, optional=False):
    if optional and value is None:
        return None
    if type(value) not in (int, float):
        raise ValueError("invalid numeric value")
    try:
        if not isfinite(value):
            raise ValueError("non-finite value")
    except OverflowError as error:
        raise ValueError("numeric value out of range") from error
    return value


def _raw_number(raw):
    token = raw.strip().replace("−", "-")
    if GROUPED_NUMBER.fullmatch(token):
        token = token.translate({ord(c): None for c in "\u2009\u202f\u00a0"})
    if not NUMBER.fullmatch(token):
        return None
    try:
        return Decimal(token.replace(",", "."))
    except InvalidOperation:
        return None


def _meta(obj):
    if obj is not None:
        if not isinstance(obj, dict):
            raise ValueError("source_metadata must be an object")
        _json(obj)  # Reject non-finite content even in nested metadata.


def _url(value):
    _str(value)
    parsed = urlparse(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("source and license URLs must be HTTP(S), without credentials")


def _selector(value):
    _obj(value, {"dataset_id", "version"})
    if not DATASET_ID.fullmatch(_str(value["dataset_id"], limit=128)):
        raise ValueError("dataset_id")
    _str(value["version"], limit=300)
    return value


def _manifest(value):
    _obj(value, MANIFEST_REQUIRED, MANIFEST_OPTIONAL)
    if type(value["schema_version"]) is not int or value["schema_version"] != SCHEMA_VERSION:
        raise ValueError("unsupported schema_version")
    _selector({k: value[k] for k in ("dataset_id", "version")})
    for key in ("title", "license", "citation"):
        _str(value[key])
    for key in ("source_url", "license_url"):
        _url(value[key])
    if not DIGEST.fullmatch(_str(value["data_sha256"])):
        raise ValueError("data_sha256")
    if type(value["redistributable"]) is not bool:
        raise ValueError("redistributable")
    for key in ("doi", "phase_vocabulary", "raw_filename"):
        _str(value.get(key), optional=True)
    if (value.get("raw_sha256") is None) != (value.get("raw_filename") is None):
        raise ValueError("raw_sha256 and raw_filename must be declared together")
    if value.get("raw_sha256") is not None:
        if not DIGEST.fullmatch(_str(value["raw_sha256"])):
            raise ValueError("raw_sha256")
        if value["raw_filename"] in {".", ".."} or any(ch in value["raw_filename"] for ch in "/\\:"):
            raise ValueError("raw_filename must be a basename")
    _meta(value.get("source_metadata"))
    return value


def _canonical_axis(field, unit):
    _str(field, limit=200)
    _str(unit, limit=100)
    return _canonical_valid_axis(field, unit)


@lru_cache(maxsize=1024)
def _canonical_valid_axis(field, unit):
    # The dictionary is immutable for this service process; repeating its
    # deterministic validation for every slot costs substantial import time.
    recognized = recognize_analyte(field)
    if recognized["canonical_field"] != field or unit not in UNITS:
        raise ValueError(f"unknown canonical field or unit: {field} / {unit}")
    # Composition and isotope units are never silently exchanged.
    if recognized["unit"] and recognized["unit"] != unit:
        raise ValueError(f"incompatible canonical unit for {field}")
    if field in ADDITIONAL_REPORTED_OXIDES and unit not in ADDITIONAL_RAW_OXIDE_UNITS:
        raise ValueError(f"incompatible raw oxide unit for {field}")
    if field in ELEMENTS + COMPONENTS and unit in {"ratio", "epsilon", "permil"}:
        raise ValueError(f"incompatible chemistry unit for {field}")
    if field in {"Mg#", "Cr#"} and unit not in {"ratio", "mol%"}:
        raise ValueError(f"incompatible index unit for {field}")
    if field.startswith("δ") and unit != "permil":
        raise ValueError(f"isotope delta unit for {field}")
    return field, unit


def _measurement(obj, record):
    _obj(obj, MEAS_REQUIRED, MEAS_OPTIONAL)
    field, unit = _canonical_axis(obj["field"], obj["unit"])
    if field in ADDITIONAL_REPORTED_OXIDES:
        literal,source_unit=exact_additional_oxide_header(obj.get("source_header"))
        if literal!=field or (source_unit and source_unit!=unit):
            raise ValueError(f"raw oxide field/header or unit mismatch: {field}")
    raw = _str(obj["raw_token"], optional=True, empty=True)
    parsed_raw = raw
    metadata = obj.get("source_metadata")
    _meta(metadata)
    marker = metadata.get("reference_marker") if metadata else None
    if marker is not None:
        if type(marker) not in (str, int) or not re.fullmatch(r"\d+", str(marker)) or raw is None:
            raise ValueError("invalid numeric source citation marker")
        trailer = re.search(r"\s*\[" + re.escape(str(marker)) + r"\]\s*$", raw)
        if trailer:
            parsed_raw = raw[:trailer.start()]
    value = _num(obj["value"], optional=True)
    qualifier = obj["qualifier"]
    if not isinstance(qualifier, (str, type(None))) or qualifier not in QUALIFIERS:
        raise ValueError("unsupported qualifier")
    for key in ("source_cell", "source_header"):
        _str(obj[key])
    dl = _num(obj.get("detection_limit"), optional=True)
    if dl is not None and dl < 0:
        raise ValueError("negative detection limit")
    if qualifier is None:
        if value is None or raw is None:
            raise ValueError("numeric observations require source token and value")
        parsed = _raw_number(parsed_raw)
        if parsed is None or float(parsed) != value or (value == 0 and not parsed.is_zero()):
            raise ValueError("numeric value must match the source token, not a conversion")
    elif value is not None:
        raise ValueError("qualified observations must have null numeric value")
    if qualifier == "below_detection_limit" and parsed_raw is not None and parsed_raw.lstrip().startswith("<"):
        inline_limit = _raw_number(parsed_raw.lstrip()[1:].strip())
        if inline_limit is not None and (dl is None or float(inline_limit) != dl):
            raise ValueError("inline detection limit must be retained")
    if qualifier is None and raw and raw.lstrip().startswith("<"):
        raise ValueError("censored value cannot be quantified")
    fe = _str(obj.get("reported_fe_form"), optional=True)
    if fe:
        matched = FE_ALIASES.get(fe, fe)
        if matched not in FE_FORMS or field != matched:
            raise ValueError("reported iron form conflicts with canonical field")
    default_kind = "source_derived" if (
        field in {"Total", "Mg#", "Cr#"} or field.startswith("ε") or
        re.search(r"\((?:0|t|i)\)$", field)
    ) else "measured"
    kind = obj.get("value_kind", default_kind)
    if not isinstance(kind, str) or kind not in KINDS or (default_kind == "source_derived" and kind == "measured"):
        raise ValueError("invalid value_kind")
    for key in ("method", "measurement_set", "uncertainty_kind", "standard", "correction_method"):
        _str(obj.get(key), optional=True)
    for key in ("uncertainty", "age_ma"):
        n = _num(obj.get(key), optional=True)
        if n is not None and n < 0:
            raise ValueError("invalid uncertainty or age")
    _meta(obj.get("source_metadata"))
    return {**obj, "value_kind": kind, "detection_limit": dl, "reported_fe_form": fe,
            "method": obj.get("method", record.get("method")),
            "measurement_set": obj.get("measurement_set", record.get("measurement_set"))}


def _record(obj):
    _obj(obj, REC_REQUIRED, REC_OPTIONAL)
    for key in ("source_record_id", "source_locator", "phase_original"):
        _str(obj[key])
    for key in REC_OPTIONAL - {"source_metadata", "domain", "observation_kind"} | {"phase"}:
        _str(obj.get(key), optional=True)
    domain = obj.get("domain", "mineral")
    kind = obj.get("observation_kind", "measured")
    if not isinstance(domain, str) or not isinstance(kind, str) or domain not in DOMAINS or kind not in KINDS:
        raise ValueError("invalid domain or observation_kind")
    _meta(obj.get("source_metadata"))
    if not isinstance(obj["measurements"], list) or not 1 <= len(obj["measurements"]) <= 500:
        raise ValueError("measurements")
    measurements = [_measurement(m, obj) for m in obj["measurements"]]
    cells = [m["source_cell"] for m in measurements]
    if len(cells) != len(set(cells)):
        raise ValueError("duplicate physical source cell")
    return {**obj, "domain": domain, "observation_kind": kind, "measurements": measurements}


def library_root():
    explicit = os.environ.get("PETROLAB_REFERENCE_LIBRARY_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "org.petrolab.desktop" / "reference-library-v1"


def _pack_hashes(db, manifest, dictionary_version):
    """Stream the exact source lines and indexed contents, not only row count."""
    data_hash = sha256()
    content_hash = sha256(_json([manifest, dictionary_version]).encode("utf-8") + b"\n")
    count = 0
    cursor = db.execute("SELECT * FROM reference_analysis ORDER BY id")
    source_index = next(i for i, column in enumerate(cursor.description) if column[0] == "source_line")
    indexed_columns = tuple(i for i in range(len(cursor.description)) if i != source_index)
    for row in cursor:
        line = bytes(row[source_index])
        data_hash.update(line)
        content_hash.update(_json([row[i] for i in indexed_columns]).encode("utf-8") + b"\n")
        count += 1
    for row in db.execute("SELECT * FROM reference_measurement ORDER BY analysis_id, ordinal"):
        content_hash.update(_json(list(row)).encode("utf-8") + b"\n")
    if manifest.get("raw_sha256"):
        raw_hash = sha256()
        with db.blobopen("raw_source", "content", 1, readonly=True) as blob:
            for chunk in iter(lambda: blob.read(1024 * 1024), b""):
                raw_hash.update(chunk)
        if raw_hash.hexdigest() != manifest["raw_sha256"]:
            raise ValueError("stored original source SHA-256 mismatch")
    if data_hash.hexdigest() != manifest["data_sha256"]:
        raise ValueError("stored NDJSON SHA-256 mismatch")
    return count, content_hash.hexdigest()


def _stat_key(path):
    # Installed packs are immutable standalone SQLite files. A mutable WAL or
    # rollback journal must never evade verification keyed to the main file.
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("unexpected mutable SQLite sidecar")
    info = path.stat()
    return (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev)


def _remember_verified(key, expected):
    _VERIFIED[key] = expected
    _VERIFIED.move_to_end(key)
    while len(_VERIFIED) > MAX_VERIFIED_CACHE or sum(
            len(item[3].encode("utf-8")) + 200 for item in _VERIFIED.values()) > MAX_VERIFIED_CACHE_BYTES:
        _VERIFIED.popitem(last=False)


def _extend_bounded(target, records):
    size = sum(len(_json(r).encode("utf-8")) for r in target)
    for record in records:
        size += len(_json(record).encode("utf-8"))
        if size > MAX_RESPONSE_BYTES:
            _fail("REFERENCE_RESULT_LIMIT", "Слишком большой объём справочных данных. Сузьте выборку или страницу.")
        target.append(record)


def _manifest_overlap(infos):
    checksums = set()
    raw_hashes = set()
    warnings = []
    for info in infos:
        if info["data_sha256"] in checksums:
            _fail("REFERENCE_DATASET_DUPLICATE", "Выбраны два набора с одинаковым содержимым.")
        checksums.add(info["data_sha256"])
        raw_sha = info.get("raw_sha256")
        if raw_sha and raw_sha in raw_hashes and "shared_raw_source" not in warnings:
            warnings.append("shared_raw_source")
        if raw_sha:
            raw_hashes.add(raw_sha)
    if len(infos) > 1:
        warnings.append("cross_dataset_overlap_not_verified")
    return warnings


def _origin_overlap(rows):
    seen = set()
    repeated = set()
    for row in rows:
        doi, record = row.get("origin_reference_doi"), row.get("origin_record_id")
        if doi and record:
            key = (doi.casefold(), record)
            if key in seen:
                repeated.add(key)
            seen.add(key)
    return [{"origin_reference_doi": doi, "origin_record_id": record} for doi, record in sorted(repeated)]


def _exportable(manifest):
    """A loader assertion alone is not a verified redistribution license."""
    patterns = {
        "CC0-1.0": "/publicdomain/zero/1.0/",
        "CC-BY-3.0": "/licenses/by/3.0/",
        "CC-BY-4.0": "/licenses/by/4.0/",
        "CC-BY-SA-3.0": "/licenses/by-sa/3.0/",
        "CC-BY-SA-4.0": "/licenses/by-sa/4.0/",
    }
    prefix = patterns.get(manifest["license"])
    parsed = urlparse(manifest["license_url"])
    path = parsed.path.rstrip("/") + "/"
    return bool(manifest["redistributable"] and prefix and
                parsed.hostname == "creativecommons.org" and path.startswith(prefix))


def _project_domains(connection, project_points, expected_domain, *, explicit):
    ids = [point["analysis_id"] for point in project_points]
    counts = {row["domain"]: row["n"] for row in connection.execute(
        "SELECT domain,count(*) AS n FROM rock_active_analysis WHERE analysis_id IN "
        "(SELECT value FROM json_each(?)) GROUP BY domain", (_json(ids),))}
    if sum(counts.values()) != len(ids):
        _fail("REFERENCE_DOMAIN_MISMATCH", "Часть анализов не подтверждена в текущем проекте.")
    if any(n and domain not in {expected_domain, "unknown"} for domain, n in counts.items()):
        _fail("REFERENCE_DOMAIN_MISMATCH", "Домен измерений проекта несовместим с выбранными справочными анализами.",
              expected_domain=expected_domain, domain_counts=counts)
    unknown = counts.get("unknown", 0)
    if unknown and not explicit:
        _fail("REFERENCE_DOMAIN_REQUIRED", "Укажите явно тип сравниваемых анализов (минералы или породы).",
              domain_counts=counts)
    return {"reference_domain": expected_domain, "domain_counts": counts, "unverified_count": unknown}


class ReferenceLibrary:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else library_root()

    def _default_filename(self, selector):
        return self.root / (_hash_json(_selector(selector)) + ".sqlite")

    @staticmethod
    def _unsafe_link(path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        return (stat.S_ISLNK(info.st_mode) or
                bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)))

    def _bundle_dirs(self):
        for path in sorted(self.root.glob("bundle-*")):
            if re.fullmatch(r"bundle-[0-9a-f]{64}", path.name) and not self._unsafe_link(path) and path.is_dir():
                yield path

    def _pack_paths(self):
        yield from sorted(self.root.glob("*.sqlite"))
        for bundle in self._bundle_dirs():
            yield from sorted(bundle.glob("*.sqlite"))

    def _filename(self, selector):
        default = self._default_filename(selector)
        matches = [p for p in self._pack_paths() if p.name == default.name]
        if len(matches) > 1:
            _fail("REFERENCE_DATASET_DUPLICATE", "Найдено несколько копий одной версии справочного набора.",
                  **selector)
        return matches[0] if matches else default

    @contextmanager
    def _locked(self):
        """One installer at a time; OS releases the lock even after a crash."""
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError:
            _fail("REFERENCE_INSTALL_LOCK", "Не удалось создать каталог справочной базы.")
        path = self.root / ".install.lock"
        if self._unsafe_link(path):
            _fail("REFERENCE_INSTALL_LOCK", "Небезопасный путь блокировки справочной базы.")
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError:
            _fail("REFERENCE_INSTALL_LOCK", "Не удалось открыть блокировку справочной базы.")
        locked = False
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                _fail("REFERENCE_INSTALL_LOCK", "Небезопасный путь блокировки справочной базы.")
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError:
                _fail("REFERENCE_INSTALL_BUSY", "Идёт другая установка справочных данных. Повторите после её окончания.")
            yield
        finally:
            if locked:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    if os.name == "nt":
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass  # Closing the descriptor also releases the OS lock.
            os.close(fd)

    def _read(self, path):
        if not path.is_file() or self._unsafe_link(path):
            _fail("REFERENCE_DATASET_UNAVAILABLE", "Указанная версия справочного набора недоступна.")
        db = None
        try:
            _stat_key(path)
            db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.create_function("petrolab_discovery_class", 2, lambda p,d: _discovery_keys(p,d)[0], deterministic=True)
            db.create_function("petrolab_discovery_group", 2, lambda p,d: _discovery_keys(p,d)[1], deterministic=True)
            db.execute("BEGIN")
            return db
        except (ValueError, OSError, sqlite3.Error):
            if db is not None:
                db.close()
            _fail("REFERENCE_DATASET_INVALID", "Не удалось безопасно открыть неизменяемый справочный набор.")

    def _info(self, db, path):
        try:
            return self._verified_info(db, path)
        except ImportCommandError:
            raise
        except (ValueError, TypeError, OSError, sqlite3.Error):
            _fail("REFERENCE_DATASET_INVALID", "Проверка содержимого справочного набора не пройдена.")

    def _verified_info(self, db, path):
        row = db.execute("SELECT manifest_json, dictionary_version, record_count, content_sha256 FROM pack WHERE singleton=1").fetchone()
        if row is None:
            raise ValueError("missing pack metadata")
        manifest = _manifest(_parse(row["manifest_json"]))
        if path.name != self._default_filename({k: manifest[k] for k in ("dataset_id", "version")}).name:
            raise ValueError("pack filename does not match version")
        key = str(path.resolve())
        stat_key = _stat_key(path)
        expected = (stat_key, row["record_count"], row["content_sha256"], row["manifest_json"], row["dictionary_version"])
        if _VERIFIED.get(key) != expected:
            count, digest = _pack_hashes(db, manifest, row["dictionary_version"])
            if count != row["record_count"] or digest != row["content_sha256"] or stat_key != _stat_key(path):
                _fail("REFERENCE_DATASET_INVALID", "Проверка содержимого справочного набора не пройдена.")
            _remember_verified(key, expected)
        else:
            _VERIFIED.move_to_end(key)
        return {**manifest, "analysis_count": row["record_count"], "dictionary_version": row["dictionary_version"],
                "content_sha256": row["content_sha256"]}

    def list(self):
        datasets = []
        unavailable = []
        paths = list(self._pack_paths())
        duplicates = {name for name, count in Counter(p.name for p in paths).items() if count > 1}
        for path in paths:
            if path.name in duplicates:
                if path.name not in unavailable:
                    unavailable.append(path.name)
                continue
            try:
                with closing(self._read(path)) as db:
                    datasets.append(self._info(db, path))
            except (ValueError, sqlite3.Error):
                # Opaque filename alone can identify the broken pack for diagnosis.
                unavailable.append(path.name)
        return {"datasets": sorted(datasets, key=lambda x: (x["dataset_id"], x["version"])), "unavailable": unavailable}

    def _installed_info(self, selector):
        path = self._filename(selector)
        if path.exists() or self._unsafe_link(path):
            with closing(self._read(path)) as db:
                return self._info(db, path)
        return None

    @staticmethod
    def _same_manifest(info, manifest):
        return {k: v for k, v in info.items()
                if k not in {"analysis_count", "dictionary_version", "content_sha256"}} == manifest

    @staticmethod
    def _same_rendered_content(existing, manifest, count, content_hash, staged_db):
        """Revision-safe comparison: verify rendering, not just original bytes.

        A dictionary tag participates in the index fingerprint. An unchanged
        source may therefore have a new hash under a newer tag. Compare the
        fully built, verified temporary candidate under the exact old tag;
        accept only identical rendered contents, never migrate the old pack.
        """
        if not ReferenceLibrary._same_manifest(existing, manifest) or existing["analysis_count"] != count:
            return False
        comparison_hash=content_hash
        if existing["dictionary_version"] != DICTIONARY_VERSION:
            compared_count, comparison_hash = _pack_hashes(staged_db, manifest, existing["dictionary_version"])
            if compared_count != count:
                raise ValueError("staged count mismatch")
        return existing["content_sha256"] == comparison_hash

    @staticmethod
    def _check_staged_checksum(path, expected, maximum):
        if not path.is_file() or ReferenceLibrary._unsafe_link(path) or not 0 < path.stat().st_size <= maximum:
            raise ValueError("unavailable or oversized source file")
        before = path.lstat()
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        digest = sha256()
        length = 0
        with os.fdopen(fd, "rb") as file:
            opened = os.fstat(file.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_ino != before.st_ino
                    or opened.st_dev != before.st_dev or ReferenceLibrary._unsafe_link(path)):
                raise ValueError("source changed during verification")
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                length += len(chunk)
                if length > maximum:
                    raise ValueError("source exceeds maximum byte count")
                digest.update(chunk)
        if length != opened.st_size or digest.hexdigest() != expected:
            raise ValueError("staged source SHA-256 mismatch")

    def install(self, path):
        with self._locked():
            return self._install(path)

    def _install(self, path):
        staged = Path(_str(path))
        mfpath, records = staged / "manifest.json", staged / "analyses.ndjson"
        try:
            if not staged.is_dir() or self._unsafe_link(staged) or not mfpath.is_file() or not records.is_file():
                raise ValueError("manifest.json and analyses.ndjson required")
            if (self._unsafe_link(mfpath) or self._unsafe_link(records) or mfpath.stat().st_size > MAX_LINE
                    or records.stat().st_size > MAX_DATA_BYTES):
                raise ValueError("unsupported staged package file")
            manifest = _manifest(_parse(mfpath.read_bytes()))
        except (ValueError, OSError) as exc:
            _fail("REFERENCE_PACKAGE_INVALID", "Некорректный манифест справочного набора.", reason=str(exc))
        selector = {k: manifest[k] for k in ("dataset_id", "version")}
        destination = self._filename(selector)
        temporary = None
        count = 0
        line_number = 0
        try:
            existing = self._installed_info(selector)
            if existing is not None:
                if not self._same_manifest(existing, manifest):
                    _fail("REFERENCE_VERSION_CONFLICT", "Эта версия уже существует с другими данными. Укажите новую версию.",
                          **selector)
                if existing["dictionary_version"] == DICTIONARY_VERSION:
                    # _installed_info re-verifies exact on-disk source/index
                    # fingerprints whenever immutable file identity changes.
                    # Identical incoming bytes are already scientifically
                    # validated under this dictionary; no rebuild is needed.
                    self._check_staged_checksum(records, manifest["data_sha256"], MAX_DATA_BYTES)
                    if manifest.get("raw_filename"):
                        raw_dir = staged / "raw"
                        if self._unsafe_link(raw_dir):
                            raise ValueError("unsafe original source directory")
                        self._check_staged_checksum(raw_dir / manifest["raw_filename"], manifest["raw_sha256"],
                                                    256 * 1024 * 1024)
                    return {"dataset": existing, "installed": False}
            self.root.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix=".incoming-", suffix=".tmp", dir=self.root)
            os.close(fd)
            temporary = Path(name)
            with closing(sqlite3.connect(temporary)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.executescript(SQL_SCHEMA)
                if manifest.get("raw_filename"):
                    raw_dir = staged / "raw"
                    raw_path = raw_dir / manifest["raw_filename"]
                    if self._unsafe_link(raw_dir) or self._unsafe_link(raw_path) or not raw_path.is_file():
                        raise ValueError("declared original source file unavailable")
                    raw_size = raw_path.stat().st_size
                    if not 0 < raw_size <= 256 * 1024 * 1024:
                        raise ValueError("original source file exceeds supported size")
                    db.execute("INSERT INTO raw_source VALUES(1,zeroblob(?))", (raw_size,))
                    raw_digest = sha256()
                    with raw_path.open("rb") as f, db.blobopen("raw_source", "content", 1) as blob:
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            blob.write(chunk)
                            raw_digest.update(chunk)
                    if raw_digest.hexdigest() != manifest["raw_sha256"]:
                        raise ValueError("original source SHA-256 mismatch")
                digest = sha256()
                bytes_read = 0
                with records.open("rb") as f:
                    while True:
                        line = f.readline(MAX_LINE + 1)
                        if not line:
                            break
                        line_number += 1
                        if line_number > 2_000_000:
                            raise ValueError("dataset exceeds supported row count")
                        if len(line) > MAX_LINE or not line.strip():
                            raise ValueError("oversized or empty NDJSON line")
                        bytes_read += len(line)
                        if bytes_read > MAX_DATA_BYTES:
                            raise ValueError("dataset exceeds maximum byte count")
                        digest.update(line)
                        record = _record(_parse(line))
                        cols = ("source_record_id", "domain", "observation_kind", "phase", "phase_original",
                                "phase_group", "rock", "region", "sample", "method", "reference_doi")
                        cursor = db.execute(
                            "INSERT INTO reference_analysis(" + ",".join(cols) + ",record_json,source_line) VALUES (" +
                            ",".join("?" for _ in range(len(cols) + 2)) + ")",
                            [record.get(k) for k in cols] + [_json(record), line],
                        )
                        analysis_id = cursor.lastrowid
                        db.executemany("INSERT INTO reference_measurement VALUES(?,?,?,?,?,?,?,?,?,?)", [
                            (analysis_id, i, *(m[k] for k in ("field", "unit", "value", "qualifier", "value_kind",
                                                               "reported_fe_form", "method", "measurement_set")))
                            for i, m in enumerate(record["measurements"])
                        ])
                        count += 1
                if count == 0 or digest.hexdigest() != manifest["data_sha256"]:
                    raise ValueError("empty dataset or NDJSON SHA-256 mismatch")
                # Bulk secondary indexes, with their original definitions,
                # in the same private transaction before any publication.
                for statement in SQL_INDEX_STATEMENTS:
                    db.execute(statement)
                verified_count, content_hash = _pack_hashes(db, manifest, DICTIONARY_VERSION)
                if verified_count != count:
                    raise ValueError("dataset count mismatch")
                db.execute("INSERT INTO pack VALUES(1,?,?,?,?)", (_json(manifest), DICTIONARY_VERSION, count, content_hash))
                db.commit()
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("SQLite integrity check failed")
            try:
                # A hard link is an atomic publish-without-replace on NTFS and POSIX.
                # If unavailable on the target filesystem, fail closed; never replace.
                os.link(temporary, destination)
                installed = True
            except FileExistsError:
                installed = False
                with closing(self._read(destination)) as db:
                    existing = self._info(db, destination)
                    with closing(sqlite3.connect(temporary)) as staged_db:
                        staged_db.row_factory=sqlite3.Row
                        identical=self._same_rendered_content(existing, manifest, count, content_hash, staged_db)
                    if not identical:
                        _fail("REFERENCE_VERSION_CONFLICT", "Эта версия уже существует с другими данными. Укажите новую версию.",
                              **selector)
            # Retain the full verification of the published file. Remove
            # the temporary hardlink first so its ctime no longer invalidates
            # the verification cache of the just-installed immutable file.
            temporary.unlink(missing_ok=True)
            temporary = None
            with closing(self._read(destination)) as db:
                return {"dataset": self._info(db, destination), "installed": installed}
        except ImportCommandError:
            raise
        except (ValueError, OSError, sqlite3.Error) as exc:
            _fail("REFERENCE_PACKAGE_INVALID", "Справочный набор не установлен; предыдущие версии не изменены.",
                  line=line_number, reason=str(exc))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _query_args(self, params, *, project=False):
        allowed = {"datasets", "filters", "axes"} | ({"project_projection", "project_query"} if project else {"limit", "offset"})
        _obj(dict(params), {"datasets"}, allowed - {"datasets"})
        selectors = params["datasets"]
        if not isinstance(selectors, list) or not 1 <= len(selectors) <= MAX_DATASETS:
            raise ValueError("datasets")
        selectors = [_selector(x) for x in selectors]
        if len({s["dataset_id"] for s in selectors}) != len(selectors):
            raise ValueError("Select exactly one version per dataset")
        filters = params.get("filters", {})
        _obj(filters, set(), FILTERS)
        filters = {"domain": "mineral", "observation_kind": "measured", **filters}
        for value in filters.values():
            _str(value)
        _validate_discovery_filters(filters)
        if filters["domain"] not in DOMAINS or filters["observation_kind"] not in KINDS:
            raise ValueError("invalid domain or observation_kind filter")
        axes = params.get("axes", [])
        if not isinstance(axes, list) or len(axes) > (max(map(len, PATTERN_ORDERS.values())) if project else MAX_AXES):
            raise ValueError("axes")
        compact_axes = [(_obj(a, {"field", "unit"})["field"], a["unit"]) for a in axes]
        # Calculated display labels are not entries in the raw analyte dictionary.
        # The project path validates them against the freshly recomputed,
        # server-verified axis definitions *before* accessing any reference rows.
        axis_keys = [(_str(field, limit=200), _str(unit, limit=100)) if project else _canonical_axis(field, unit)
                     for field, unit in compact_axes]
        if len(set(axis_keys)) != len(axis_keys):
            raise ValueError("duplicate axes")
        return selectors, filters, axis_keys

    @staticmethod
    def _where(filters, axes=()):
        conditions, args = _reference_filter_conditions(filters)
        joins = []
        for i, (field, unit) in enumerate(axes):
            m = f"m{i}"
            joins.append(f"JOIN reference_measurement {m} ON {m}.analysis_id=a.id AND {m}.field=? AND {m}.unit=?")
            conditions.extend([
                f"{m}.value IS NOT NULL", f"{m}.qualifier IS NULL", f"{m}.value_kind='measured'",
                f"(SELECT count(*) FROM reference_measurement d WHERE d.analysis_id=a.id AND d.field={m}.field AND d.unit={m}.unit)=1",
            ])
            if field in FE_FORMS:
                conditions.append(f"{m}.reported_fe_form IS NOT NULL")
            if i:
                # All axes must come from the same reported analytical context.
                conditions.extend([f"{m}.method IS m0.method", f"{m}.measurement_set IS m0.measurement_set"])
        params = [x for axis in axes for x in axis] + args
        return " FROM reference_analysis a " + " ".join(joins) + " WHERE " + " AND ".join(conditions), params

    def _counts(self, db, filters, axis_keys):
        sql, args = self._where(filters)
        total = db.execute("SELECT count(*)" + sql, args).fetchone()[0]
        if not axis_keys:
            return total, total
        sql, args = self._where(filters, axis_keys)
        numeric = db.execute("SELECT count(*)" + sql, args).fetchone()[0]
        return total, numeric

    def _counts_verified(self, db, info, filters, axis_keys):
        # Caller has opened this pack and validated _info in the same read
        # snapshot. Counts depend solely on immutable content + exact filters.
        key = _json([info["content_sha256"], filters, axis_keys, DISCOVERY_VOCABULARY_VERSION])
        if len(key.encode("utf-8")) > MAX_COUNT_KEY_BYTES:
            return self._counts(db, filters, axis_keys)
        if key in _COUNT_CACHE:
            _COUNT_CACHE.move_to_end(key)
            return _COUNT_CACHE[key]
        result = self._counts(db, filters, axis_keys)
        _COUNT_CACHE[key] = result
        if len(_COUNT_CACHE) > MAX_COUNT_CACHE:
            _COUNT_CACHE.popitem(last=False)
        return result

    @staticmethod
    def _matched(record, axes):
        matches = []
        for field, unit in axes:
            observations = [m for m in record["measurements"] if (m["field"], m["unit"]) == (field, unit)]
            item = {"field": field, "unit": unit, "status": "missing", "value": None,
                    "measurements": observations}
            if len(observations) > 1:
                item["status"] = "ambiguous"
            elif observations:
                m = observations[0]
                item["measurement"] = m
                item["status"] = m["qualifier"] or ("not_measured" if m["value_kind"] != "measured" else
                                                   "uncertain_fe_form" if field in FE_FORMS and not m["reported_fe_form"]
                                                   else "numeric")
                if item["status"] == "numeric":
                    item["value"] = m["value"]
            matches.append(item)
        contexts = {(m["measurement"].get("method"), m["measurement"].get("measurement_set"))
                    for m in matches if m["status"] == "numeric"}
        if len(contexts) > 1:
            for m in matches:
                if m["status"] == "numeric":
                    m.update(status="analytical_context_mismatch", value=None)
        return matches

    def _rows(self, db, selector, filters, axes, limit, offset=0, *, only_numeric=False):
        sql, args = self._where(filters, axes if only_numeric else ())
        # Page narrow, stable row IDs first. Avoid scanning or sorting
        # multi-kilobyte record_json/source_line payloads for skipped rows.
        page_sql = "SELECT a.id" + sql + " ORDER BY a.id LIMIT ? OFFSET ?"
        result_sql = ("SELECT record.record_json FROM (" + page_sql +
                      ") AS page JOIN reference_analysis record ON record.id=page.id ORDER BY page.id")
        for row in db.execute(result_sql, (*args, limit, offset)):
            record = _parse(row[0])
            yield {**record, **selector, "matched_axes": self._matched(record, axes)}

    def query(self, params):
        selectors, filters, axes = self._query_args(params)
        limit, offset = params.get("limit", 100), params.get("offset", 0)
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE or type(offset) is not int or offset < 0:
            raise ValueError("limit or offset")
        total = plottable_total = 0
        rows = []
        infos = []
        skip = offset
        for selector in selectors:
            path = self._filename(selector)
            with closing(self._read(path)) as db:
                info = self._info(db, path)
                infos.append(info)
                _manifest_overlap(infos)
                count, numeric = self._counts_verified(db, info, filters, axes)
                total += count
                plottable_total += numeric
                if skip >= count:
                    skip -= count
                elif len(rows) < limit:
                    _extend_bounded(rows, ({**row, "discovery": discovery_classification(row.get("phase"), domain=row["domain"])}
                                           for row in self._rows(db, selector, filters, axes, limit - len(rows), skip)))
                    skip = 0
        return {"total": total, "plottable_total": plottable_total, "rows": rows,
                "limit": limit, "offset": offset, "filters": filters, "datasets": selectors,
                "warnings": _manifest_overlap(infos), "overlapping_origins": _origin_overlap(rows),
                "discovery_vocabulary_version": DISCOVERY_VOCABULARY_VERSION}

    def facets(self, params):
        """Read-only exact per-version coverage; metadata counts, not pooling."""
        _obj(dict(params), set(), {"datasets", "filters", "axes"})
        requested = params.get("datasets")
        inventory = self.list() if requested is None else None
        selectors = ([{k: item[k] for k in ("dataset_id", "version")} for item in inventory["datasets"]]
                     if inventory is not None else requested)
        if not isinstance(selectors, list) or len(selectors) > MAX_FACET_DATASETS:
            _fail("REFERENCE_FACETS_LIMIT", "Слишком много версий справочников. Выберите наборы явно.")
        selectors = [_selector(x) for x in selectors]
        if len({(s["dataset_id"], s["version"]) for s in selectors}) != len(selectors):
            raise ValueError("duplicate dataset versions")
        # Use the same validation as the actual reference query; one dummy
        # selector suffices for validating filters and exact measured axes.
        _, filters, axes = self._query_args({
            "datasets": [{"dataset_id": "facet-validation", "version": "1"}],
            "filters": params.get("filters", {}), "axes": params.get("axes", []),
        })
        datasets = []
        combined = {name: Counter() for name in FACET_FIELDS}
        unknown = Counter()
        truncated = set()
        for selector in selectors:
            path = self._filename(selector)
            with closing(self._read(path)) as db:
                info = self._info(db, path)
                total, plottable = self._counts_verified(db, info, filters, axes)
                by_field = {}
                local_unknown = {}
                local_truncated = []
                for field in FACET_FIELDS:
                    # Omit only the facet's own selection: changing phase
                    # still respects domain, observation_kind, rock and method.
                    sql, args = self._where({k: v for k, v in filters.items() if k != field})
                    expression = _reference_field(field)
                    other = db.execute("SELECT count(*)" + sql + f" AND {expression} IS NULL", args).fetchone()[0]
                    local_unknown[field] = other
                    unknown[field] += other
                    values = db.execute(f"SELECT {expression} AS value, count(*) AS n" + sql +
                                        f" AND {expression} IS NOT NULL GROUP BY {expression} "
                                        "ORDER BY n DESC, value LIMIT ?", (*args, MAX_FACET_VALUES+1)).fetchall()
                    if len(values) > MAX_FACET_VALUES:
                        local_truncated.append(field)
                        truncated.add(field)
                    by_field[field] = [{"value": value["value"], "count": value["n"]}
                                       for value in values[:MAX_FACET_VALUES]]
                    combined[field].update({value["value"]: value["n"] for value in values[:MAX_FACET_VALUES]})
                info = {**info, "total": total, "plottable_total": plottable,
                        "facets": by_field, "facet_unknown_counts": local_unknown,
                        "facet_truncated_fields": local_truncated, "exportable": _exportable(info)}
                _extend_bounded(datasets, [info])
        combined_options = {}
        for field in FACET_FIELDS:
            ranked = sorted(combined[field].items(), key=lambda item: (-item[1], item[0]))
            if len(ranked) > MAX_FACET_VALUES:
                truncated.add(field)
            combined_options[field] = [{"value": value, "count": count}
                                       for value, count in ranked[:MAX_FACET_VALUES]]
        matching = [item for item in datasets if item["plottable_total"] > 0]
        id_counts = Counter(item["dataset_id"] for item in matching)
        ambiguous = sorted(key for key, count in id_counts.items() if count > 1)
        sha_ids = {}
        for item in matching:
            sha_ids.setdefault(item["data_sha256"], set()).add(item["dataset_id"])
        duplicate_ids = sorted({dataset_id for ids in sha_ids.values() if len(ids) > 1 for dataset_id in ids})
        automatic = [{k: item[k] for k in ("dataset_id", "version")} for item in matching
                     if item["dataset_id"] not in ambiguous and item["dataset_id"] not in duplicate_ids]
        result = {
            "datasets": datasets, "facets": combined_options, "filters": filters,
            "facet_unknown_counts": dict(unknown), "facet_truncated_fields": sorted(truncated),
            "compatible_datasets": automatic, "ambiguous_dataset_ids": ambiguous,
            "duplicate_content_dataset_ids": duplicate_ids, "selection_limit": MAX_DATASETS,
            "can_select_all": len(automatic) <= MAX_DATASETS,
            "compatibility_basis": "exact_raw_numeric_axes" if axes else "filters_only",
            "counts_scope": "record_counts_per_dataset_version_not_independent_samples",
            "discovery_vocabulary_version": DISCOVERY_VOCABULARY_VERSION,
            "unavailable": inventory["unavailable"] if inventory else [],
        }
        if len(_json(result).encode("utf-8")) > MAX_RESPONSE_BYTES:
            _fail("REFERENCE_RESULT_LIMIT", "Слишком большой объём справочных данных. Сузьте выборку.")
        return result

    @staticmethod
    def _pattern_vertices(record, axes, normalization):
        """One reported analytical context; no interpolation across gaps."""
        elements = [field for field, _ in axes]
        contexts = set()
        vertices = []
        for index, field in enumerate(elements):
            observations = [m for m in record["measurements"]
                            if m["field"] == field and m["unit"] in {"ppm", "ppb"}]
            vertex = {"element": field, "u": index / (len(elements) - 1), "v": None,
                      "ratio": None, "status": "missing", "measurements": observations}
            if len(observations) > 1:
                vertex["status"] = "duplicate_measurements"
            elif observations:
                m = observations[0]
                contexts.add((m.get("method"), m.get("measurement_set")))
                if m["qualifier"]:
                    vertex["status"] = m["qualifier"]
                elif m["value_kind"] != "measured":
                    vertex["status"] = "not_measured"
                else:
                    value = m["value"]
                    ratio = normalized_pattern_value(value, m["unit"], normalization["concentrations"][field])
                    vertex.update(ratio=ratio, status="numeric" if ratio is not None else
                                  "nonpositive" if value <= 0 else "ratio_out_of_range")
            vertices.append(vertex)
        if len(contexts) > 1:
            for vertex in vertices:
                if vertex["status"] == "numeric":
                    vertex.update(ratio=None, status="analytical_context_mismatch")
        return vertices

    @staticmethod
    def _project_calculated_evidence(connection, projection):
        """Check source basis of the exact *plotted* project operands.

        Project coordinate computation is authoritative. Check old headers
        against the shared scientific Fe guard; don't recalculate or silently
        drop the user's plotted points to make a reference layer appear safe.
        """
        from .desktop_workflow import _measurement_numeric_value
        from .formula_service import _source_total_iron_mismatch

        inputs = {}
        for point in projection["points"]:
            point_ids = {m["measurement_id"] for axis in point.get("axis_inputs", [])
                         for m in axis.get("measurements", [])}
            point_ids.update(m for axis in point.get("axis_inputs", []) for m in axis.get("input_measurement_ids", []))
            if not point_ids:
                _fail("REFERENCE_PROJECT_INPUT_UNVERIFIED", "Не найдены подтверждённые исходные измерения расчётной точки.")
            inputs[point["analysis_id"]] = point_ids
        ids = sorted({m for point_ids in inputs.values() for m in point_ids})
        rows = {r["measurement_id"]: dict(r) for r in connection.execute(
            "SELECT measurement_id,analysis_id,canonical_field,unit,raw_token,qualifier,value_status,"
            "reported_fe_form,source_column_name,method,measurement_set FROM measurement "
            "WHERE measurement_id IN (SELECT value FROM json_each(?))", (_json(ids),))}
        if set(rows) != set(ids):
            _fail("REFERENCE_PROJECT_INPUT_UNVERIFIED", "Не найдены подтверждённые исходные измерения расчётной точки.")
        for analysis_id, point_ids in inputs.items():
            context = set()
            for measurement_id in point_ids:
                row = rows[measurement_id]
                if row["analysis_id"] != analysis_id:
                    _fail("REFERENCE_PROJECT_INPUT_UNVERIFIED", "Источники расчётной точки относятся к разным анализам.",
                          analysis_id=analysis_id)
                if _source_total_iron_mismatch(row):
                    _fail("REFERENCE_IRON_FORM_UNCONFIRMED",
                          "Заголовок измерения проекта указывает на другую форму суммарного железа. Проверьте импорт.",
                          analysis_id=analysis_id, measurement_id=measurement_id)
                value = _measurement_numeric_value(row)
                if value is None or (row["unit"] == "wt.%" and not 0 <= value <= 100):
                    _fail("REFERENCE_PROJECT_INPUT_UNVERIFIED", "Расчётная точка проекта содержит непроверенное или недопустимое измерение.",
                          analysis_id=analysis_id, measurement_id=measurement_id)
                context.add((row["method"], row["measurement_set"]))
            if len(context) > 1:
                _fail("REFERENCE_PROJECT_CONTEXT_MISMATCH", "Расчётные оси проекта используют разные аналитические контексты.",
                      analysis_id=analysis_id)

    @staticmethod
    def _calculated_axis_details(plans):
        from .reference_calculated_axes import _VERSION
        details = []
        for plan in plans:
            key, operation, operands = plan["definition"]
            item = {"field": key[0], "unit": key[1],
                    "value_kind": "petrolab_calculated" if operation else "measured",
                    "axis_definition": plan["axis"], "operation": operation,
                    "required_components": [list(x) for x in plan["required"]]}
            if operation=="molar_cation_ratio":
                from .oxide_molar_ratio import molar_basis
                item["molar_cation_ratio_basis"]=molar_basis(operands[0][0])
            if operation in ("apfu", "formula_ratio"):
                formula = plan["formula"]
                method = formula["method"]
                item["formula_basis"] = {k: formula[k] for k in
                    ("method_id", "method_version", "method_definition_fingerprint", "project_run_ids")}
                for field in ("oxygen_basis", "cation_basis", "iron_policy", "oh_basis"):
                    item["formula_basis"][field] = method.get(field)
                if "sulfur_basis" in method:
                    item["formula_basis"]["sulfur_basis"] = method["sulfur_basis"]
                    item["formula_basis"]["basis_note"] = "Elemental ratios to measured S, not structural formula or valence"
                if "project_droop_trial_diagnostics" in formula:
                    item["formula_basis"]["project_droop_trial_diagnostics"] = formula["project_droop_trial_diagnostics"]
                if operation == "formula_ratio":
                    basis = "phosphorus_basis" if method.get("phosphorus_basis") else "sulfur_basis"
                    item["formula_basis"][basis] = method[basis]
                    item["formula_basis"]["unit"] = method["formula_axis_unit"]
            details.append(item)
        return {"version": _VERSION, "definitions": details}

    def project(self, params, *, project_connection=None):
        selectors, filters, axes = self._query_args(params, project=True)
        projection = params.get("project_projection")
        if not isinstance(projection, dict):
            raise ValueError("project_projection")
        kind = projection.get("kind")
        pattern = kind in PATTERN_ORDERS
        if not (pattern and 2 <= len(axes) <= len(PATTERN_ORDERS[kind]) and
                all(unit in {"ppm", "ppb"} for _, unit in axes) or
                kind == "binary" and len(axes) == 2 or kind == "ternary" and len(axes) == 3):
            _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Справочный слой поддерживает бинарные, тройные и концентрационные диаграммы РЗЭ.")
        if projection.get("fields"):
            _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Отключите геометрические поля перед изменением общей шкалы.")
        source_hash = projection.get("projection_sha256")
        if not isinstance(source_hash, str) or not DIGEST.fullmatch(source_hash):
            _fail("REFERENCE_PROJECTION_INVALID", "Исходная проекция изменилась. Постройте диаграмму заново.")
        # JavaScript can reserialize integral floats as ints; compare the exact
        # service-generated hash against a fresh snapshot, not against JSON
        # reserialized by the client. Never trust client-supplied coordinates.
        query = _obj(params.get("project_query"), {"project_database_path", "kind", "axes"},
                     {"analysis_ids", "hidden_analysis_ids", "hidden_source_ids", "layers", "normalization"})
        if query["kind"] != kind:
            raise ValueError("project query kind")
        path = Path(_str(query["project_database_path"]))
        if project_connection is None and not path.is_file():
            _fail("PROJECT_FILE_UNAVAILABLE", "Выбранный файл проекта недоступен.")
        if project_connection is None:
            conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            context = closing(conn)
        else:
            context = nullcontext(project_connection)
        plans = None
        calculated_details = None
        with context as conn:
            projection = query_plot_data(path, kind, query["axes"], query.get("analysis_ids"),
                                         query.get("hidden_analysis_ids"), query.get("hidden_source_ids"),
                                         query.get("layers"), normalization=query.get("normalization"), read_only=True,
                                         require_reported_fe=True, project_connection=conn)
            if projection["projection_sha256"] != source_hash:
                _fail("REFERENCE_PROJECTION_INVALID", "Исходная проекция изменилась. Постройте диаграмму заново.")
            if projection["fields"]:
                _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Отключите геометрические поля перед изменением общей шкалы.")
            project_axes = projection.get("axes")
            if not isinstance(project_axes, list) or len(project_axes) != len(axes):
                raise ValueError("project projection axes")
            if any(not isinstance(a, dict) or (a["field"], a["unit"]) != expected
                   for a, expected in zip(project_axes, axes)):
                _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Оси справочной проекции не совпадают с осями проекта.")
            calculated = any("calculation" in a or "formula" in a for a in project_axes)
            for axis, (field, unit) in zip(project_axes, axes):
                if "calculation" in axis or "formula" in axis:
                    continue  # Validated by query_plot_data and the scientific calculation helper below.
                _canonical_axis(field, unit)
                if (field in {"Total", "Mg#", "Cr#"} or field.startswith("ε") or
                        re.search(r"\((?:0|t|i)\)$", field)):
                    _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Расчётные показатели источника не являются измеренными осями.")
            domain_scope = _project_domains(conn, projection["points"], filters["domain"],
                                            explicit="domain" in params.get("filters", {}))
            if calculated:
                from .reference_calculated_axes import prepare_reference_axes
                if pattern or filters["observation_kind"] != "measured":
                    _fail("REFERENCE_CALCULATION_UNSUPPORTED", "Расчёт литературных осей доступен только для индивидуальных измерений.")
                plans = prepare_reference_axes(conn, project_axes)
                blocked = [{"field": p["definition"][0][0], "reason": p["reason"]} for p in plans if p["reason"]]
                if blocked:
                    _fail("REFERENCE_CALCULATION_UNSUPPORTED", "Не подтверждён общий метод расчётных осей.",
                          axes=blocked)
                formulae = [p["formula"] for p in plans if p["definition"][1] in ("apfu", "formula_ratio")]
                if formulae:
                    if filters["domain"] != "mineral":
                        _fail("REFERENCE_CALCULATION_UNSUPPORTED", "Формульные и элементные отношения вычисляются только для индивидуальных минеральных анализов.")
                    scopes = {(f["method_id"], f["method_version"], f["method_definition_fingerprint"],
                               tuple(f["project_run_ids"]), f["scope"]) for f in formulae}
                    if len(scopes) != 1:
                        _fail("REFERENCE_CALCULATION_UNSUPPORTED", "Для расчётных минеральных осей требуется один метод и один набор подтверждённых расчётов.",
                              reason="project_formula_basis_mismatch")
                if not projection["points"]:
                    _fail("REFERENCE_CALCULATION_UNSUPPORTED", "В проекте нет действительных точек для этой расчётной оси.",
                          reason="project_calculated_points_unavailable")
                self._project_calculated_evidence(conn, projection)
                calculated_details = self._calculated_axis_details(plans)
        if not isinstance(projection.get("points"), list):
            raise ValueError("project projection points")
        project_points = [dict(p) for p in projection["points"]]
        if not pattern:
            for p in project_points:
                if not isinstance(p.get("values"), list) or len(p["values"]) != len(axes):
                    raise ValueError("project point values")
                for value in p["values"]:
                    _num(value)
        rows = []
        total = 0
        count_numeric = 0
        dataset_metadata = []
        for selector in selectors:
            path = self._filename(selector)
            with closing(self._read(path)) as db:
                info = self._info(db, path)
                dataset_metadata.append(info)
                _manifest_overlap(dataset_metadata)
                count, numeric = self._counts_verified(db, info, filters, () if pattern or plans is not None else axes)
                total += count
                count_numeric += numeric
                if count_numeric > MAX_OVERLAY:
                    _fail("REFERENCE_OVERLAY_LIMIT", "Слишком много справочных точек. Сузьте выборку.",
                          maximum=MAX_OVERLAY, count_at_least=count_numeric)
                _extend_bounded(rows, self._rows(db, selector, filters, () if pattern or plans is not None else axes, numeric,
                                                 only_numeric=not pattern and plans is None))
        points = []
        calculated_exclusions = []
        reasons = Counter()
        for row in rows:
            if pattern:
                row["vertices"] = self._pattern_vertices(row, axes, projection["normalization"])
                if any(vertex["ratio"] is not None for vertex in row["vertices"]):
                    points.append(row)
                continue
            if plans is not None:
                from .reference_calculated_axes import reference_axis_values
                row["matched_axes"] = reference_axis_values(row, plans)
                failure = next((m["status"] for m in row["matched_axes"] if m["status"] != "numeric"), None)
                if failure:
                    reasons[failure] += 1
                    calculated_exclusions.append({
                        **{k: row.get(k) for k in ("dataset_id", "version", "source_record_id", "source_locator",
                                                   "reference_doi", "reference_citation", "phase_original", "phase")},
                        "reason": failure, "matched_axes": row["matched_axes"]})
                    continue
            values = [m["value"] for m in row["matched_axes"]]
            if any(value is None for value in values):
                raise ValueError("reference projection mismatch")
            row["values"] = values
            if kind == "ternary":
                coordinates = _ternary_coordinates(values)
                if coordinates is None:
                    if plans is not None:
                        failure = "negative_component" if min(values) < 0 else "zero_component_sum"
                        reasons[failure] += 1
                        calculated_exclusions.append({
                            **{k: row.get(k) for k in ("dataset_id", "version", "source_record_id", "source_locator",
                                                       "reference_doi", "reference_citation", "phase_original", "phase")},
                            "reason": failure, "matched_axes": row["matched_axes"]})
                    continue
                row.update(coordinates)
            points.append(row)
        ticks = _binary_coordinates([*project_points, *points]) if kind == "binary" else []
        if pattern:
            ticks = [projection["ticks"][0], pattern_coordinates([*project_points, *points])]
        if not points:
            # Existing project coordinate order/ticks are retained exactly in
            # case every reference row was rejected.
            ticks = projection.get("ticks", [])
        result = {"rows": points, "total": total, "plottable_total": len(points),
                  "excluded_count": total - len(points), "datasets": selectors, "filters": filters,
                  "dataset_metadata": dataset_metadata,
                  "project_points": project_points, "ticks": ticks, "project_projection_sha256": source_hash}
        result["export_blockers"] = [{"dataset_id": item["dataset_id"], "version": item["version"],
                                     "reason": "license_unverified_for_redistribution"}
                                    for item in dataset_metadata if not _exportable(item)]
        result["exportable"] = not result["export_blockers"]
        result["domain_scope"] = domain_scope
        result["warnings"] = _manifest_overlap(dataset_metadata)
        if filters["observation_kind"] == "unknown":
            result["warnings"].append("reference_observation_granularity_unknown")
        if domain_scope["unverified_count"]:
            result["warnings"].append("project_domain_unverified")
        if project_points and points:
            result["warnings"].append("analytical_method_equivalence_not_established")
        result["overlapping_origins"] = _origin_overlap(points)
        if result["overlapping_origins"]:
            result["warnings"].append("explicit_origin_overlap")
        if pattern:
            result["normalization"] = projection["normalization"]
        if plans is not None:
            result["calculated_axes"] = calculated_details
            result["exclusions"] = calculated_exclusions
            result["exclusion_reasons"] = dict(sorted(reasons.items()))
        if len(_json(result).encode("utf-8")) > MAX_RESPONSE_BYTES:
            _fail("REFERENCE_RESULT_LIMIT", "Слишком большой объём справочных данных. Сузьте выборку.")
        # Version selection is part of a discovery-filtered comparison's
        # reproducible scientific selection. Existing exact-phase-only plot
        # hashes remain stable after installing this browsing capability.
        if any(field in filters for field in DISCOVERY_FIELDS):
            result["discovery_vocabulary_version"] = DISCOVERY_VOCABULARY_VERSION
        result["reference_projection_sha256"] = _hash_json(result)
        return result

    def export(self, params):
        _obj(dict(params), {"datasets", "axes", "project_query", "project_projection",
                            "reference_projection_sha256", "output_path"}, {"filters"})
        output = Path(_str(params["output_path"]))
        if output.suffix.lower() != ".json":
            raise ValueError("reference export must use .json")
        payload = {k: v for k, v in params.items() if k not in {"output_path", "reference_projection_sha256"}}
        projection = self.project(payload)
        if params["reference_projection_sha256"] != projection["reference_projection_sha256"]:
            _fail("REFERENCE_PROJECTION_INVALID", "Справочная проекция изменилась. Обновите рисунок перед экспортом.")
        if projection.get("exportable") is not True:
            _fail("REFERENCE_EXPORT_LICENSE", "Для части источников нет разрешения на распространение данных.")
        data = _json({"schema_version": 1, "kind": "reference_plot_provenance",
                      "plot_kind": payload["project_query"]["kind"],
                      "project_axes": payload["project_query"]["axes"],
                      "projection": projection}).encode("utf-8")
        temporary = None
        try:
            fd, name = tempfile.mkstemp(prefix=".reference-export-", dir=output.parent)
            temporary = Path(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, output)  # exclusive publish, never overwrite
        except FileExistsError:
            _fail("EXPORT_FILE_EXISTS", "Файл уже существует. Выберите другое имя.")
        except OSError:
            _fail("EXPORT_FAILED", "Не удалось сохранить сведения об источниках.")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return {"output_path": str(output), "sha256": sha256(data).hexdigest(),
                "reference_projection_sha256": projection["reference_projection_sha256"]}


def review_saved_reference_layer(connection, panel, spec):
    """Review the same pinned source versions and exact unchanged project projection, without publishing anything."""
    layer = _obj(panel["reference_layer"],
                 {"datasets", "filters", "reference_projection_sha256", "project_projection_sha256"})
    axes = [{k: v for k, v in a.items() if k not in {"scale", "manual_range"}} for a in panel["axes"]]
    if panel["kind"] not in {"binary", "ternary", *PATTERN_ORDERS}:
        _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Раскладка не поддерживает справочный слой.")
    # query_plot_data and project() validate exact raw or supported calculated
    # axis definitions, including the saved model fingerprint and run IDs.
    if spec.get("photo_view") or spec["input"]["kind"] != "analysis_snapshot":
        _fail("REFERENCE_PROJECTION_UNSUPPORTED", "Справочный слой нельзя привязать к отдельным аналитическим точкам или фото.")
    query = {"kind": panel["kind"], "axes": axes,
             "project_database_path": connection.execute("PRAGMA database_list").fetchone()[2],
             "analysis_ids": spec["input"]["analysis_ids"],
             "hidden_analysis_ids": spec["hidden_analysis_ids"],
             "hidden_source_ids": spec.get("hidden_source_ids", []), "layers": spec.get("layers", [])}
    if panel["kind"] in PATTERN_ORDERS:
        query["normalization"] = panel["normalization"]
    payload = {"datasets": layer["datasets"], "filters": layer["filters"],
               "axes": [{"field": a["field"], "unit": a["unit"]} for a in axes],
               "project_query": query,
               "project_projection": {"kind": panel["kind"], "projection_sha256": layer["project_projection_sha256"]}}
    return ReferenceLibrary().project(payload, project_connection=connection)


def validate_saved_reference_layer(connection, panel, spec):
    """Check exact version, scope and projection in the caller's transaction."""
    layer = panel["reference_layer"]
    comparison = review_saved_reference_layer(connection, panel, spec)
    if comparison["reference_projection_sha256"] != layer["reference_projection_sha256"]:
        _fail("REFERENCE_PROJECTION_INVALID", "Сохранённая версия справочного слоя недоступна или её данные изменились.")
    return layer


def command(operation, params):
    library = ReferenceLibrary()
    try:
        if operation == "list":
            _obj(dict(params), set())
            return library.list()
        if operation == "install":
            _obj(dict(params), {"path"})
            return library.install(params["path"])
        if operation == "install_bundle":
            from .reference_bundle import install_bundle
            return install_bundle(library, params)
        if operation == "query":
            return library.query(params)
        if operation == "facets":
            return library.facets(params)
        if operation == "axis_quality":
            from .reference_axis_quality import axis_quality
            return axis_quality(library,params)
        if operation == "coverage":
            from .reference_coverage import coverage
            return coverage(library, params)
        if operation in {"density", "density_rows", "density_export"}:
            from .reference_density import density, density_rows, density_export
            return {"density":density, "density_rows":density_rows, "density_export":density_export}[operation](library, params)
        if operation == "project":
            return library.project(params)
        if operation == "export":
            return library.export(params)
        raise ValueError("operation")
    except sqlite3.Error:
        _fail("REFERENCE_DATASET_INVALID", "Справочный набор не читается. Исходные данные проекта не изменены.")
