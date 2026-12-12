"""Read models for project overview and global analysis search."""

from contextlib import closing
import json
import operator
from pathlib import Path
import re
from urllib.parse import quote, urlsplit
from uuid import UUID

from .analyte_dictionary import UNIT_PATTERNS, recognize_analyte, split_unit
from .desktop_workflow import _measurement_numeric_value, analysis_identities
from .import_apply import _id, open_project
from .import_preview import ImportCommandError

_PUBLICATION_FIELDS = json.dumps([
    "Source", "Publication authors", "Publication year", "Publication title", "Publication journal", "DOI", "Publication URL",
])
_DOI_PREFIX = r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)"
_COMPOSITION_CONDITION = re.compile(r"([^<>=]+?)\s*(<=|>=|=|<|>|≤|≥)\s*([+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][+-]?\d+)?)\s*(.+)")
_COMPOSITION_OPERATORS = {
    "<": operator.lt, "<=": operator.le, "≤": operator.le, "=": operator.eq,
    ">=": operator.ge, "≥": operator.ge, ">": operator.gt,
}
_PHRASE_FIELDS = {
    "анализ": "query", "образец": "query", "минерал": "mineral",
    "источник": "source", "метод": "method", "год": "publication_year", "состав": "composition",
}
_PHRASE_METHOD = re.compile(r"(?:EPMA|WDS|EDS|LA[- ]ICP[- ]MS|ICP[- ]MS|SIMS|TIMS|XRF)", re.I)
_PHRASE_SOURCE = re.compile(r"(.+?)\s+из\s+(статьи|файла)\s+(.+)", re.I)


def _publication_link(field, value):
    value = value.strip()
    if field == "DOI":
        identifier = re.sub(_DOI_PREFIX, "", value, flags=re.IGNORECASE)
        if re.fullmatch(r"10\.\d{4,9}/[^\s]+", identifier):
            return "https://doi.org/" + quote(identifier, safe="/")
    if field == "Publication URL" and not any(character.isspace() or ord(character) < 32 for character in value):
        try:
            link = urlsplit(value)
            if link.scheme in {"https", "http"} and link.hostname and link.username is None and link.password is None:
                return value
        except ValueError:
            pass
    return None


def _search_text(value):
    if not isinstance(value, str) or len(value) > 300:
        raise ValueError("search")
    return value.strip().casefold()


def _composition_condition(value):
    if isinstance(value, str) and len(value) <= 300:
        value = value.strip()
        if not value:
            return None
        match = _COMPOSITION_CONDITION.fullmatch(value)
        if match:
            field_text = match[1].strip()
            _, field_suffix_unit = split_unit(field_text)
            analyte = recognize_analyte(field_text)
            unit = next((name for name, pattern in UNIT_PATTERNS if re.fullmatch(pattern, match[4], re.I)), None)
            threshold = _measurement_numeric_value({"raw_token": match[3], "qualifier": None, "value_status": "numeric"})
            if (analyte["canonical_field"] and not field_suffix_unit and unit
                    and analyte["unit"] in (None, unit) and threshold is not None):
                return analyte["canonical_field"], unit, _COMPOSITION_OPERATORS[match[2]], threshold
    raise ImportCommandError("SEARCH_COMPOSITION_INVALID", "Укажите компонент, знак сравнения, число и единицу. Пример: F > 2 мас.%.")


def interpret_search_phrase(phrase):
    if not isinstance(phrase, str) or not phrase.strip() or len(phrase) > 300:
        raise ImportCommandError("SEARCH_PHRASE_INVALID", "Введите запрос длиной от 1 до 300 символов.")
    filters = {}
    terms = re.split(r"\s*,\s+|\s*;\s*", phrase.strip())
    for term in terms:
        label, separator, value = term.partition(":")
        key = _PHRASE_FIELDS.get(label.strip().casefold()) if separator else None
        if key:
            parts = {key: value.strip()}
        elif _PHRASE_METHOD.fullmatch(term):
            parts = {"method": term}
        elif match := _PHRASE_SOURCE.fullmatch(term):
            source = match[3].strip()
            parts = {"mineral": match[1].strip(), "source": source}
            if match[2].casefold() == "статьи" and (citation := re.fullmatch(r"(.+?)\s+(\d{4})", source)):
                parts.update(source=citation[1], publication_year=citation[2])
        elif re.search(r"[<>=≤≥]", term):
            parts = {"composition": term}
        else:
            parts = {"query": term}
        if filters.keys() & parts.keys() or not all(parts.values()):
            raise ImportCommandError("SEARCH_PHRASE_INVALID", "Укажите каждое условие один раз и заполните его значение.")
        filters.update(parts)
    if "composition" in filters:
        _composition_condition(filters["composition"])
    if "publication_year" in filters and not re.fullmatch(r"[0-9]{4}", filters["publication_year"]):
        raise ImportCommandError("SEARCH_PHRASE_INVALID", "Укажите год публикации четырьмя цифрами.")
    return filters


def search_analyses(database_path, query="", mineral="", source="", method="", source_id="", limit=50, offset=0, sample_id="", *, ids_only=False,
                    analysis_ids=None, composition="", publication_year=""):
    if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
        raise ValueError("pagination")
    exact_source = _search_text(source_id)
    exact_sample = _search_text(sample_id)
    condition = _composition_condition(composition)
    if analysis_ids is not None and (not isinstance(analysis_ids, list)
            or not all(isinstance(value, str) and str(UUID(value)) == value for value in analysis_ids)
            or len(analysis_ids) != len(set(analysis_ids))):
        raise ValueError("analysis_ids")
    parameters = dict(zip(("query", "mineral", "source", "method"), map(_search_text, (query, mineral, source, method))))
    year = _search_text(publication_year)
    if year and not re.fullmatch(r"[0-9]{4}", year):
        raise ImportCommandError("SEARCH_PHRASE_INVALID", "Укажите год публикации четырьмя цифрами.")
    parameters.update(exact_source=exact_source, exact_sample=exact_sample, publication_fields=_PUBLICATION_FIELDS, publication_year=year,
                      query_doi=re.sub(_DOI_PREFIX, "", parameters["query"]) or parameters["query"],
                      source_doi=re.sub(_DOI_PREFIX, "", parameters["source"]) or parameters["source"])
    selection_join = ""
    selection_position = "NULL"
    order = " ORDER BY created_at DESC, sheet_name, source_row_number, source_column_number, analysis_id"
    if analysis_ids is not None:
        parameters["selection_ids"] = json.dumps(analysis_ids)
        selection_join = "JOIN json_each(:selection_ids) AS selected ON selected.value = a.analysis_id"
        selection_position = "selected.key"
        order = " ORDER BY selection_position"
    with closing(open_project(database_path)) as connection:
        connection.create_function("casefold", 1, lambda value: str(value or "").casefold(), deterministic=True)
        composition_filter = ""
        if condition:
            field, unit, compare, threshold = condition
            parameters.update(composition_field=field, composition_unit=unit)

            def matches_composition(token, qualifier, status):
                number = _measurement_numeric_value({"raw_token": token, "qualifier": qualifier, "value_status": status})
                return number is not None and compare(number, threshold)

            connection.create_function("matches_composition", 3, matches_composition, deterministic=True)
            composition_predicate = """
                m.canonical_field = :composition_field AND m.unit = :composition_unit
                AND matches_composition(m.raw_token, m.qualifier, m.value_status)
            """
            composition_filter = f"""
                  AND EXISTS (
                      SELECT 1 FROM measurement m WHERE m.analysis_id = c.analysis_id
                        AND {composition_predicate}
                  )
            """
        connection.execute("BEGIN")
        projection = f"""
            WITH candidates AS (
                SELECT a.analysis_id, a.identity_json, a.sheet_name, a.source_row_number, a.block_id, recipe.recipe_revision_id,
                       {selection_position} AS selection_position,
                       a.source_column_number, a.created_at, s.source_id, s.display_name AS source_name,
                       s.source_fingerprint_sha256 AS source_sha256,
                       json_extract(e.sample_association_json, '$.sample_id') AS sample_id,
                       COALESCE(p.sample_name, json_extract(e.sample_association_json, '$.reported.value'), '') AS sample_name,
                       COALESCE(json_extract(e.mineral_verification_json, '$.accepted.target'),
                                json_extract(e.mineral_assignment_json, '$.value'),
                                json_extract(e.reported_mineral_json, '$.value'), '') AS mineral,
                       COALESCE(json_extract(e.analytical_method_json, '$.value'), '') AS method
                FROM analysis a JOIN source_file s ON s.source_id = a.source_id
                {selection_join}
                JOIN import_batch b ON b.import_batch_id = a.import_batch_id
                JOIN import_recipe_revision recipe ON recipe.recipe_revision_id = b.recipe_revision_id
                LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
                LEFT JOIN analysis_import_semantics e ON e.analysis_id = a.analysis_id
                LEFT JOIN sample p ON p.sample_id = json_extract(e.sample_association_json, '$.sample_id')
                WHERE b.status = 'applied' AND x.import_batch_id IS NULL
            ), links AS (
                SELECT l.analysis_id, l.source_id, p.description_json
                FROM analysis_publication l JOIN publication_source p USING(source_id) WHERE l.linked=1
            ), matches AS (
                SELECT * FROM candidates c
                WHERE (instr(casefold(identity_json || ' ' || sample_name || ' ' || mineral || ' ' || method || ' ' || source_name || ' ' || sheet_name), :query)
                       OR EXISTS (SELECT 1 FROM links l, json_each(l.description_json) f WHERE l.analysis_id=c.analysis_id
                                  AND instr(casefold(f.value), CASE WHEN f.key='doi' THEN :query_doi ELSE :query END))
                       OR EXISTS (SELECT 1 FROM analysis_source_metadata m WHERE m.analysis_id = c.analysis_id
                                  AND m.canonical_field IN (SELECT value FROM json_each(:publication_fields))
                                  AND instr(casefold(m.raw_token), CASE WHEN m.canonical_field = 'DOI' THEN :query_doi ELSE :query END)))
                  AND instr(casefold(mineral), :mineral) AND instr(casefold(method), :method)
                  AND (instr(casefold(source_name), :source)
                       OR EXISTS (SELECT 1 FROM links l, json_each(l.description_json) f WHERE l.analysis_id=c.analysis_id
                                  AND instr(casefold(f.value), CASE WHEN f.key='doi' THEN :source_doi ELSE :source END))
                       OR EXISTS (SELECT 1 FROM analysis_source_metadata m WHERE m.analysis_id = c.analysis_id
                                  AND m.canonical_field IN (SELECT value FROM json_each(:publication_fields))
                                  AND instr(casefold(m.raw_token), CASE WHEN m.canonical_field = 'DOI' THEN :source_doi ELSE :source END)))
                  AND (:exact_source = '' OR source_id = :exact_source OR EXISTS (
                       SELECT 1 FROM links l WHERE l.analysis_id=c.analysis_id AND l.source_id=:exact_source))
                  AND (:exact_sample = '' OR sample_id = :exact_sample)
                  AND (:publication_year = '' OR EXISTS (SELECT 1 FROM links l WHERE l.analysis_id=c.analysis_id
                       AND json_extract(l.description_json,'$.year')=:publication_year) OR EXISTS (
                       SELECT 1 FROM analysis_source_metadata y
                       WHERE y.analysis_id = c.analysis_id AND y.canonical_field = 'Publication year'
                         AND trim(y.raw_token) = :publication_year))
                  {composition_filter}
            )
        """
        if ids_only:
            ids = connection.execute(projection + "SELECT analysis_id FROM matches" + order, parameters)
            return {"analysis_ids": [row[0] for row in ids]}
        total = connection.execute(projection + "SELECT count(*) FROM matches", parameters).fetchone()[0]
        rows = connection.execute(projection + """
            SELECT * FROM matches
        """ + order + " LIMIT :limit OFFSET :offset", {**parameters, "limit": limit, "offset": offset}).fetchall()
        page_ids = json.dumps([row["analysis_id"] for row in rows])
        composition_matches = {}
        if condition and rows:
            for entry in connection.execute(f"""
                SELECT m.analysis_id, m.measurement_id, m.canonical_field AS field, m.raw_token, m.unit, m.source_cell
                FROM measurement m
                WHERE m.analysis_id IN (SELECT value FROM json_each(:ids)) AND {composition_predicate}
                ORDER BY m.source_column_index, m.rowid
            """, {**parameters, "ids": page_ids}):
                measurement = dict(entry)
                composition_matches.setdefault(measurement.pop("analysis_id"), []).append(measurement)
        publications = {}
        linked = {}
        for item in connection.execute("""SELECT l.analysis_id, l.source_id, p.description_json
                FROM analysis_publication l JOIN publication_source p USING(source_id)
                WHERE l.linked=1 AND l.analysis_id IN (SELECT value FROM json_each(?))
                ORDER BY p.created_at""", (page_ids,)):
            description = json.loads(item["description_json"])
            linked.setdefault(item["analysis_id"], []).append({
                **description, "source_id": item["source_id"], "doi_url": _publication_link("DOI", description["doi"])})
        for entry in connection.execute("""
            SELECT analysis_id, canonical_field, raw_token, source_cell FROM analysis_source_metadata
            WHERE analysis_id IN (SELECT value FROM json_each(:ids))
              AND canonical_field IN (SELECT value FROM json_each(:fields))
              AND trim(raw_token) <> ''
            ORDER BY source_row_number, source_column_index
        """, {"ids": page_ids, "fields": _PUBLICATION_FIELDS}):
            field, value = entry["canonical_field"], entry["raw_token"]
            publications.setdefault(entry["analysis_id"], []).append({
                "field": field, "value": value, "source_cell": entry["source_cell"], "url": _publication_link(field, value),
            })
        analyses = []
        for row, fields in analysis_identities(connection, rows):
            record = dict(row)
            record["identity"] = fields.get("Analysis") or fields.get("Point") or fields.get("Sample") or next((value for value in fields.values() if value), "")
            record.pop("recipe_revision_id")
            record.pop("identity_json")
            record.pop("selection_position")
            record["publication_metadata"] = publications.get(row["analysis_id"], [])
            record["linked_publications"] = linked.get(row["analysis_id"], [])
            if condition:
                record["composition_matches"] = composition_matches[row["analysis_id"]]
            analyses.append(record)
        return {"analyses": analyses, "total": total, "offset": offset, "has_more": offset + len(analyses) < total}


def project_overview(database_path, *, existing_only=False):
    with closing(open_project(database_path, existing_only=existing_only)) as connection:
        connection.execute("BEGIN")
        identity = connection.execute("SELECT project_id FROM project_identity WHERE singleton = 1").fetchone()[0]
        imports = connection.execute("""
            SELECT b.import_batch_id, b.source_id, s.display_name AS source_name, b.applied_at,
                   (SELECT COUNT(*) FROM analysis WHERE import_batch_id = b.import_batch_id) AS analysis_count
            FROM import_batch b JOIN source_file s ON s.source_id = b.source_id
            LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
            WHERE b.status = 'applied' AND x.import_batch_id IS NULL AND json_type(b.plan_json, '$.manual_entry') IS NULL
            ORDER BY b.applied_at DESC, b.rowid DESC LIMIT 12
        """).fetchall()
        groups = connection.execute("""
            SELECT g.id, g.name, g.created_at, g.created_by,
                   (SELECT COUNT(*) FROM work_group_analysis WHERE work_group_id = g.id) AS analysis_count
            FROM work_group g ORDER BY g.created_at DESC, g.rowid DESC LIMIT 5
        """).fetchall()
        name = Path(database_path).stem.replace("-", " ")
        tasks = connection.execute("SELECT id, title, completed, revision FROM project_work_plan_task ORDER BY rowid")
        return {"project_id": identity, "project_name": "Локальный проект PetroLab" if name == "petrolab v2" else name,
                "recent_imports": [dict(row) for row in imports], "recent_groups": [dict(row) for row in groups],
                "work_plan": [{**dict(row), "completed": bool(row["completed"])} for row in tasks]}


def save_work_plan_task(database_path, task_id, title, completed, expected_revision):
    if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 240 or type(completed) is not bool
            or type(expected_revision) is not int or expected_revision < 0
            or (task_id is None and expected_revision != 0)
            or (task_id is not None and (not isinstance(task_id, str) or len(task_id) != 36 or expected_revision == 0))):
        raise ValueError("work_plan_task")
    title = title.strip()
    revision = expected_revision + 1
    with closing(open_project(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if task_id is None:
            task_id = _id()
            connection.execute("INSERT INTO project_work_plan_task VALUES (?, ?, ?, ?)",
                               (task_id, title, completed, revision))
        else:
            result = connection.execute("""
                UPDATE project_work_plan_task SET title = ?, completed = ?, revision = ?
                WHERE id = ? AND revision = ?
            """, (title, completed, revision, task_id, expected_revision))
            if result.rowcount != 1:
                raise ImportCommandError("WORK_PLAN_TASK_CONFLICT", "Задача изменилась. Откройте обзор заново перед сохранением.")
    return {"id": task_id, "title": title, "completed": completed, "revision": revision}
