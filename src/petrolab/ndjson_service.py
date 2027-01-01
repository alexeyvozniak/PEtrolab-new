"""Versioned NDJSON boundary between the desktop shell and application services."""

from __future__ import annotations

import json
from sqlite3 import Error as SQLiteError
import sys
import uuid
from collections.abc import Callable, Mapping
from typing import Any, TextIO

from . import isotope_age, partition_coefficients, reference_library, rock_chemistry_compare, rock_harker, rock_isotopes, rocks
from .clean_table import classify_clean_table
from .import_workspace import ImportWorkspaceStore
from .work_groups import create_work_group, list_work_groups
from .generations import assign_generation, list_generations, undo_generation
from .operation_journal import list_operations, open_operation, undo_operation
from .publication_links import catalog as publication_sources, review_links
from .selection_export import export_selection_csv, export_selection_xlsx
from .table_views import list_table_views, save_table_view
from .edit_drafts import check_edit_draft, commit_edit_draft, list_edit_drafts, save_edit_draft
from .project_navigation import interpret_search_phrase, project_overview, save_work_plan_task, search_analyses
from .sample_workspace import add_sample_note, change_point_link, get_point_analyses, get_analysis_photo_locations, get_project_sample, list_project_points, list_project_samples, save_sample_context, undo_point_link
from .manual_analysis import create_manual_analysis
from .media_links import change_media_link, create_media_region, import_linked_photo, list_media_links
from .plot_data import list_plot_specifications, open_plot_specification, review_plot_reference_specification, plot_catalog, query_analytical_point_plot, query_plot_data, query_zoning_profile, record_plot_visibility, save_plot_specification, undo_plot_visibility
from .plot_gradient import plot_gradient_values
from .plot_export import export_plot
from .profile_export import export_profile
from .plot_colors import (get_project_plot_colors, save_project_plot_colors,
                          get_project_plot_presets, save_project_plot_presets)
from .selection_summary import selection_summary
from .desktop_workflow import apply_bulk_ignore_scope, apply_bulk_unit_scope, bulk_ignore_scopes, bulk_unit_scopes, list_project_analyses, list_project_mineral_identifications, suggest_import_recipe
from .import_apply import (
    apply_import_plan,
    check_linked_source,
    open_import_recipe_revision,
    retract_latest_import,
    rollback_incomplete_batch,
    save_import_recipe_revision,
)
from .import_preview import (
    ImportCommandError,
    inspect_source,
    run_import_inspect_source,
    run_import_plan_create,
    run_import_preview_window,
    run_import_recipe_validate,
)
from .manual_mapping import review_duplicate_candidates, revise_import_mapping, revise_import_mappings, revise_import_sections
from .media_import import (apply_media_import_plan, create_analytical_point, create_media_import_plan, inspect_media_folder,
                           inspect_media_sources, load_media_import_draft, save_media_import_draft)
from .media_display import export_media_batch, export_media_original, export_media_rendered, preview_input_media, preview_project_media
from .sample_trend import review_sample_trend
from .rock_normalization import review_rock_normalization
from .statistics_service import (
    list_calculation_runs, open_calculation_run, review_group_comparison, review_statistics,
    run_clustering, run_group_comparison, save_calculated_cluster,
)
from .formula_service import formula_inputs, list_formula_methods, list_formula_runs, open_formula_run, review_formula, run_formula
from .publication import (
    capture_publication_media, capture_publication_plot, capture_publication_table, export_publication,
    prepare_publication, preview_publication_figure, publication_catalog,
)
from .project_archive import (check_project_archive_export, export_project_archive, inspect_project_archive,
                              restore_project_archive, restore_reviewed_archive)
from .workspace_snapshots import (
    apply_analysis_template, list_analysis_templates, list_workspace_snapshots, open_workspace_snapshot,
    save_analysis_template, save_workspace_snapshot,
)


PROTOCOL_VERSION = "1.0"


def _error(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def _source_path(params: Mapping[str, Any]) -> str:
    path = params.get("source_path")
    if not isinstance(path, str) or not path:
        raise ValueError("source_path")
    return path


def _recipe(params: Mapping[str, Any]) -> dict[str, Any]:
    recipe = params.get("recipe")
    if not isinstance(recipe, dict):
        raise ValueError("recipe")
    return recipe


def _project_database_path(params: Mapping[str, Any]) -> str:
    path = params.get("project_database_path")
    if not isinstance(path, str) or not path:
        raise ValueError("project_database_path")
    return path


def _source_id(params: Mapping[str, Any]) -> str:
    source_id = params.get("source_id")
    if not isinstance(source_id, str) or not source_id:
        raise ValueError("source_id")
    return source_id


def _import_batch_id(params: Mapping[str, Any]) -> str:
    import_batch_id = params.get("import_batch_id")
    if not isinstance(import_batch_id, str) or not import_batch_id:
        raise ValueError("import_batch_id")
    return import_batch_id


def _optional_supersedes_revision_id(params: Mapping[str, Any]) -> str | None:
    value = params.get("supersedes_recipe_revision_id")
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("supersedes_recipe_revision_id")
    return value


def _string(params: Mapping[str, Any], name: str) -> str:
    value = params.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError(name)
    return value


def _integer(params: Mapping[str, Any], name: str) -> int:
    value = params.get(name)
    if not isinstance(value, int):
        raise ValueError(name)
    return value


def _optional_string(params: Mapping[str, Any], name: str) -> str | None:
    value = params.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(name)
    return value


def _string_list(params: Mapping[str, Any], name: str) -> list[str]:
    value = params.get(name)
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise ValueError(name)
    return value


def _object_list(params: Mapping[str, Any], name: str) -> list[dict[str, Any]]:
    value = params.get(name)
    if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
        raise ValueError(name)
    return value


def _object(params: Mapping[str, Any], name: str) -> dict[str, Any]:
    value = params.get(name)
    if not isinstance(value, dict):
        raise ValueError(name)
    return value


def _dispatch_import_inspect(params: Mapping[str, Any]) -> dict[str, Any]:
    return run_import_inspect_source(_source_path(params))


def _dispatch_import_clean_table_classify(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": classify_clean_table(inspect_source(_source_path(params)))}


def _dispatch_import_preview_window(params: Mapping[str, Any]) -> dict[str, Any]:
    return run_import_preview_window(
        _source_path(params),
        _string(params, "sheet_name"),
        _integer(params, "start_row"),
        int(params.get("row_count", 12)),
        int(params.get("start_column", 0)),
        int(params.get("column_count", 24)),
    )


def _dispatch_recipe_suggest(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": suggest_import_recipe(_source_path(params))}


def _dispatch_recipe_bulk_scopes(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": bulk_unit_scopes(_source_path(params), _recipe(params))}


def _dispatch_recipe_apply_bulk_unit(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": apply_bulk_unit_scope(
        _source_path(params), _recipe(params), _string(params, "bulk_scope_id"), _string(params, "unit")
    )}


def _dispatch_recipe_bulk_ignore_scopes(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": bulk_ignore_scopes(_source_path(params), _recipe(params))}


def _dispatch_recipe_apply_bulk_ignore(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": apply_bulk_ignore_scope(
        _source_path(params), _recipe(params), _string(params, "bulk_scope_id")
    )}


def _dispatch_recipe_revise_mapping(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": revise_import_mapping(
        _source_path(params),
        _recipe(params),
        _string(params, "sheet_name"),
        _integer(params, "source_column_index"),
        _string(params, "target"),
        _optional_string(params, "canonical_field"),
        _optional_string(params, "unit"),
    )}


def _dispatch_recipe_revise_mappings(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": revise_import_mappings(
        _source_path(params),
        _recipe(params),
        _object_list(params, "decisions"),
    )}


def _dispatch_recipe_revise_sections(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": revise_import_sections(
        _source_path(params),
        _recipe(params),
        _object_list(params, "decisions"),
    )}


def _dispatch_recipe_review_duplicates(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": review_duplicate_candidates(
        _source_path(params),
        _recipe(params),
        _string(params, "decision"),
    )}


def _dispatch_recipe_validate(params: Mapping[str, Any]) -> dict[str, Any]:
    return run_import_recipe_validate(_source_path(params), _recipe(params))


def _dispatch_plan_create(params: Mapping[str, Any]) -> dict[str, Any]:
    return run_import_plan_create(_source_path(params), _recipe(params))


def _dispatch_plan_apply(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": apply_import_plan(_project_database_path(params), _source_path(params), _recipe(params))}


def _dispatch_project_analyses_list(params: Mapping[str, Any]) -> dict[str, Any]:
    raw_limit = params.get("limit", 500)
    raw_offset = params.get("offset", 0)
    if not isinstance(raw_limit, int) or not isinstance(raw_offset, int):
        raise ValueError("limit")
    return {"result": list_project_analyses(_project_database_path(params), raw_limit, raw_offset)}


def _dispatch_analysis_get(params: Mapping[str, Any]) -> dict[str, Any]:
    analysis_id = params.get("analysis_id")
    if not isinstance(analysis_id, str) or str(uuid.UUID(analysis_id)) != analysis_id:
        raise ValueError("analysis_id")
    analyses = list_project_analyses(_project_database_path(params), 1, analysis_id=analysis_id)["analyses"]
    if not analyses:
        raise ImportCommandError("ANALYSIS_NOT_FOUND", "Анализ больше недоступен.")
    return {"result": analyses[0]}


def _dispatch_project_mineral_identification_list(params: Mapping[str, Any]) -> dict[str, Any]:
    raw_limit = params.get("limit", 500)
    raw_offset = params.get("offset", 0)
    if not isinstance(raw_limit, int) or not isinstance(raw_offset, int):
        raise ValueError("limit")
    return {"result": list_project_mineral_identifications(_project_database_path(params), raw_limit, raw_offset)}


def _dispatch_project_last_import_retract(params: Mapping[str, Any]) -> dict[str, Any]:
    reason = params.get("reason", "user_retracted")
    if not isinstance(reason, str) or not reason:
        raise ValueError("reason")
    return {"result": retract_latest_import(_project_database_path(params), reason)}


def _dispatch_linked_source_check(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": check_linked_source(_project_database_path(params), _source_id(params))}


def _dispatch_batch_rollback(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": rollback_incomplete_batch(_project_database_path(params), _import_batch_id(params))}


def _dispatch_recipe_save_revision(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": save_import_recipe_revision(
        _project_database_path(params), _source_id(params), _recipe(params), _optional_supersedes_revision_id(params)
    )}


def _dispatch_recipe_open_revision(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": open_import_recipe_revision(
        _project_database_path(params), _string(params, "recipe_revision_id"), _source_path(params)
    )}


def _dispatch_analytical_point_create(params: Mapping[str, Any]) -> dict[str, Any]:
    sample_id = params.get("sample_id")
    return {"result": create_analytical_point(
        _project_database_path(params),
        _string(params, "sample_name") if sample_id is None else "",
        _string(params, "point_name"),
        _string_list(params, "analysis_ids"),
        _string(params, "link_type"),
        sample_id=sample_id, actor=params.get("actor"),
    )}


def _dispatch_point_registry(params: Mapping[str, Any]) -> dict[str, Any]:
    filters = params.get("filters", {})
    if not isinstance(filters, dict) or filters.keys() - {
        "sample_id", "method", "has_image", "min_analyses", "query", "offset", "limit",
    }:
        raise ValueError("point_registry_filters")
    return {"result": list_project_points(_project_database_path(params), **filters)}


def _dispatch_media_inspect(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": inspect_media_sources(_string_list(params, "source_paths"))}


def _dispatch_media_plan(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": create_media_import_plan(_project_database_path(params), _object_list(params, "assignments"))}


def _dispatch_media_apply(params: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": apply_media_import_plan(_project_database_path(params), _object(params, "plan"),
                                              draft_fingerprint=params.get("draft_fingerprint"))}


COMMANDS: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    "reference.list": lambda params: {"result": reference_library.command("list", params)},
    "reference.install": lambda params: {"result": reference_library.command("install", params)},
    "reference.install_bundle": lambda params: {"result": reference_library.command("install_bundle", params)},
    "reference.query": lambda params: {"result": reference_library.command("query", params)},
    "reference.facets": lambda params: {"result": reference_library.command("facets", params)},
    "reference.axis_quality": lambda params: {"result": reference_library.command("axis_quality", params)},
    "reference.coverage": lambda params: {"result": reference_library.command("coverage", params)},
    "reference.density": lambda params: {"result": reference_library.command("density", params)},
    "reference.density_rows": lambda params: {"result": reference_library.command("density_rows", params)},
    "reference.density_export": lambda params: {"result": reference_library.command("density_export", params)},
    "reference.project": lambda params: {"result": reference_library.command("project", params)},
    "reference.export": lambda params: {"result": reference_library.command("export", params)},
    "workspace.snapshot.save": lambda params: {"result": save_workspace_snapshot(
        _project_database_path(params), params.get("name"), params.get("state"),
    )},
    "workspace.snapshot.list": lambda params: {"result": list_workspace_snapshots(_project_database_path(params))},
    "workspace.snapshot.open": lambda params: {"result": open_workspace_snapshot(
        _project_database_path(params), params.get("id"),
    )},
    "workspace.template.save": lambda params: {"result": save_analysis_template(
        _project_database_path(params), params.get("name"), params.get("plot_id"),
        params.get("table_view_id"), params.get("calculation_run_id"),
    )},
    "workspace.template.list": lambda params: {"result": list_analysis_templates(_project_database_path(params))},
    "workspace.template.apply": lambda params: {"result": apply_analysis_template(
        _project_database_path(params), params.get("id"), params.get("analysis_ids"), params.get("name"),
        formula_run_ids=params.get("formula_run_ids"),
    )},
    "project.archive.export": lambda params: {"result": export_project_archive(
        _project_database_path(params), params.get("output_path"), params.get("level"),
    )},
    "project.archive.check_export": lambda params: {"result": check_project_archive_export(
        _project_database_path(params), params.get("level"),
    )},
    "project.archive.inspect": lambda params: {"result": inspect_project_archive(params.get("archive_path"))},
    "project.archive.restore_reviewed": lambda params: {"result": restore_reviewed_archive(
        _project_database_path(params), params.get("archive_path"), params.get("destination_path"),
        params.get("manifest"), params.get("replace_confirmed"),
    )},
    "project.archive.restore": lambda params: {"result": restore_project_archive(
        params.get("archive_path"), params.get("destination_path"),
    )},
    "publication.sources": lambda params: {"result": publication_sources(_project_database_path(params), params.get("query", ""))},
    "publication.links.review": lambda params: {"result": review_links(_project_database_path(params), params)},
    "publication.links.apply": lambda params: {"result": review_links(_project_database_path(params), params, commit=True)},
    "publication.catalog": lambda params: {"result": publication_catalog(_project_database_path(params))},
    "publication.capture_plot": lambda params: {"result": capture_publication_plot(
        _project_database_path(params), params.get("capture"), params.get("caption", ""),
    )},
    "publication.capture_table": lambda params: {"result": capture_publication_table(
        _project_database_path(params), params.get("analysis_ids"),
    )},
    "publication.capture_media": lambda params: {"result": capture_publication_media(
        _project_database_path(params), params.get("media_asset_id"), params.get("options"),
    )},
    "plot.export": lambda params: {"result": export_plot(
        params.get("svg"), params.get("format"), params.get("output_path"), params.get("width_mm"), params.get("dpi"),
        params.get("outline_text", False),
    )},
    "publication.prepare": lambda params: {"result": prepare_publication(
        _project_database_path(params), params.get("name"), params.get("items"),
        params.get("profile", "neutral"), params.get("width_mm"),
    )},
    "publication.preview_figure": lambda params: {"result": preview_publication_figure(
        params.get("source_path"), params.get("expected_sha256"),
    )},
    "publication.export": lambda params: {"result": export_publication(
        _project_database_path(params), params.get("name"), params.get("items"),
        params.get("expected_fingerprint"), params.get("output_path"),
        params.get("profile", "neutral"), params.get("width_mm"),
    )},
    "project.rocks.normalization.review": lambda params: {"result": review_rock_normalization(
        _project_database_path(params), params.get("input"), params.get("cohort"), params.get("options"),
    )},
    "statistics.sample_trend.review": lambda params: {"result": review_sample_trend(
        _project_database_path(params), params.get("input"), params.get("features"), params.get("cohort"),
    )},
    "statistics.review": lambda params: {"result": review_statistics(
        _project_database_path(params), params.get("input"), params.get("features"),
    )},
    "statistics.cluster.run": lambda params: {"result": run_clustering(
        _project_database_path(params), params.get("input"), params.get("features"),
        params.get("review_fingerprint"), params.get("parameters"),
    )},
    "statistics.comparison.review": lambda params: {"result": review_group_comparison(
        _project_database_path(params), params.get("work_group_ids"), params.get("features"),
    )},
    "statistics.comparison.run": lambda params: {"result": run_group_comparison(
        _project_database_path(params), params.get("work_group_ids"), params.get("features"),
        params.get("review_fingerprint"), params.get("independent"),
    )},
    "statistics.cluster.save_group": lambda params: {"result": save_calculated_cluster(
        _project_database_path(params), params.get("run_id"), params.get("cluster"), params.get("name"), params.get("actor"),
    )},
    "formula.methods.list": lambda _: {"result": list_formula_methods()},
    "formula.inputs": lambda params: {"result": formula_inputs(_project_database_path(params), params.get("analysis_id"), params.get("method_id"))},
    "formula.review": lambda params: {"result": review_formula(_project_database_path(params), params.get("method_id"),
        params.get("analysis_id"), params.get("measurement_ids"))},
    "formula.run": lambda params: {"result": run_formula(_project_database_path(params), params.get("method_id"),
        params.get("analysis_id"), params.get("measurement_ids"), params.get("input_fingerprint"), params.get("method_definition_fingerprint"))},
    "formula.run.open": lambda params: {"result": open_formula_run(_project_database_path(params), params.get("run_id"))},
    "formula.runs.list": lambda params: {"result": list_formula_runs(_project_database_path(params), params.get("analysis_id"))},
    "statistics.runs.list": lambda params: {"result": list_calculation_runs(
        _project_database_path(params), include_comparisons=params.get("include_comparisons") is True,
    )},
    "statistics.run.open": lambda params: {"result": open_calculation_run(_project_database_path(params), params.get("run_id"))},
    "plot_spec.save": lambda params: {"result": save_plot_specification(
        _project_database_path(params), params.get("name"), params.get("analysis_ids"), params.get("panels"),
        params.get("colors"), params.get("hidden_analysis_ids", []), params.get("hidden_source_ids", []),
        params.get("layers"), category_style=params.get("category_style"), photo_view=params.get("photo_view"),
    )},
    "plot_spec.list": lambda params: {"result": list_plot_specifications(_project_database_path(params))},
    "plot_spec.open": lambda params: {"result": open_plot_specification(_project_database_path(params), params.get("id"))},
    "plot_spec.review_reference": lambda params: {"result": review_plot_reference_specification(_project_database_path(params), params.get("id"))},
    "plot_visibility.hide": lambda params: {"result": record_plot_visibility(
        _project_database_path(params), params.get("analysis_ids"), True, session_id=params.get("session_id"),
    )},
    "plot_visibility.restore": lambda params: {"result": record_plot_visibility(
        _project_database_path(params), params.get("analysis_ids"), False, session_id=params.get("session_id"),
    )},
    "plot_visibility.undo": lambda params: {"result": undo_plot_visibility(
        _project_database_path(params), _string(params, "operation_id"), _string(params, "session_id"),
        params.get("hidden_analysis_ids"),
    )},
    "project.selection.summary": lambda params: {"result": selection_summary(_project_database_path(params),params.get("analysis_ids"))},
    "project.plot_presets.get": lambda params: {"result": get_project_plot_presets(_project_database_path(params))},
    "project.plot_presets.save": lambda params: {"result": save_project_plot_presets(
        _project_database_path(params), params.get("preferences"), params.get("expected_revision"))},
    "project.plot_colors.get": lambda params: {"result": get_project_plot_colors(_project_database_path(params))},
    "project.plot_colors.save": lambda params: {"result": save_project_plot_colors(
        _project_database_path(params), params.get("scheme"), params.get("expected_revision"))},
    "plot_data.gradient": lambda params: {"result": plot_gradient_values(_project_database_path(params), params.get("axis"), params.get("analysis_ids"))},
    "plot_data.catalog": lambda params: {"result": plot_catalog(_project_database_path(params), params.get("analysis_ids"),
                                                               include_formula=params.get("include_formula", False),
                                                               include_categories=params.get("include_categories", False))},
    "plot_data.query_points": lambda params: {"result": query_analytical_point_plot(
        _project_database_path(params), params.get("kind"), params.get("axes"), params.get("bindings"),
        params.get("hidden_analysis_ids"), params.get("hidden_source_ids"),
    )},
    "plot_data.query": lambda params: {"result": query_plot_data(
        _project_database_path(params), params.get("kind"), params.get("axes"), params.get("analysis_ids"),
        params.get("hidden_analysis_ids"), params.get("hidden_source_ids"), params.get("layers"),
        normalization=params.get("normalization"),
    )},
    "photo.profile.query": lambda params: {"result": query_zoning_profile(
        _project_database_path(params), params.get("media_asset_id"), params.get("points"),
        params.get("axis"), params.get("reference_px"), params.get("reference_um"),
        calibration_points=params.get("calibration_points"),
    )},
    "photo.profile.export": lambda params: {"result": export_profile(
        _project_database_path(params), params.get("media_asset_id"), params.get("points"),
        params.get("axis"), params.get("reference_px"), params.get("reference_um"), params.get("output_path"),
        calibration_points=params.get("calibration_points"),
    )},
    "project.overview": lambda params: {"result": project_overview(
        _project_database_path(params), existing_only=params.get("existing_only") is True,
    )},
    "project.work_plan.save": lambda params: {"result": save_work_plan_task(
        _project_database_path(params), params.get("task_id"), params.get("title"), params.get("completed"),
        params.get("expected_revision"),
    )},
    "project.rocks.list": lambda params: {"result": rocks.list_rocks(_project_database_path(params), params)},
    "project.rocks.isotopes.preview": lambda params: {"result": rock_isotopes.preview(_project_database_path(params), params)},
    "isotope.age.methods.list": lambda params: {"result": isotope_age.catalog()},
    "isotope.age.calculate": lambda params: {"result": isotope_age.calculate(params)},
    "partition.coefficients.catalog": lambda params: {"result": partition_coefficients.catalog()},
    "partition.coefficients.calculate": lambda params: {"result": partition_coefficients.calculate(params)},
    "project.rocks.sources": lambda params: {"result": rocks.list_sources(_project_database_path(params), params)},
    "project.rocks.analyses": lambda params: {"result": rocks.list_analyses(_project_database_path(params), params)},
    "project.rocks.sample": lambda params: {"result": rocks.get_sample(_project_database_path(params), params)},
    "project.rocks.unlinked": lambda params: {"result": rocks.list_unlinked(_project_database_path(params), params)},
    "project.rocks.type.save": lambda params: {"result": rocks.save_type(_project_database_path(params), params)},
    "project.rocks.assignment.save": lambda params: {"result": rocks.save_assignment(_project_database_path(params), params)},
    "project.rocks.analysis_domain.save": lambda params: {"result": rocks.save_domain(_project_database_path(params), params)},
    "project.samples.list": lambda params: {"result": list_project_samples(
        _project_database_path(params), params.get("include_thin_sections", False))},
    "project.points.list": _dispatch_point_registry,
    "project.sample.get": lambda params: {"result": get_project_sample(_project_database_path(params), params.get("sample_id"))},
    "project.sample.context.save": lambda params: {"result": save_sample_context(
        _project_database_path(params), params.get("sample_id"), params.get("context"), params.get("expected_revision"),
    )},
    "project.sample.note.add": lambda params: {"result": add_sample_note(
        _project_database_path(params), params.get("sample_id"), params.get("author"), params.get("body"),
    )},
    "analysis.photos": lambda params: {"result": get_analysis_photo_locations(_project_database_path(params), params.get("analysis_id"))},
    "analytical_point.analyses": lambda params: {"result": get_point_analyses(
        _project_database_path(params), params.get("point_id"),
    )},
    "analytical_point.analysis.create_manual": lambda params: {"result": create_manual_analysis(
        _project_database_path(params), params.get("point_id"), params.get("entry"),
    )},
    "analytical_point.link.set": lambda params: {"result": change_point_link(
        _project_database_path(params), params.get("point_id"), params.get("analysis_id"), params.get("actor"), params.get("link_type"),
        analysis_ids=params.get("analysis_ids"),
    )},
    "analytical_point.link.undo": lambda params: {"result": undo_point_link(
        _project_database_path(params), _string(params, "operation_id"), _string(params, "actor"),
    )},
    "media.preview_input": lambda params: {"result": preview_input_media(
        _source_path(params), params.get("region"), params.get("expected_fingerprint"),
    )},
    "media.region.create": lambda params: {"result": create_media_region(
        _project_database_path(params), params.get("media_asset_id"), params.get("geometry"),
    )},
    "media.links.list": lambda params: {"result": list_media_links(_project_database_path(params), params.get("spatial_annotation_id"))},
    "media.link.set": lambda params: {"result": change_media_link(
        _project_database_path(params), params.get("spatial_annotation_id"), params.get("media_asset_id"), params.get("attached"),
    )},
    "media.link.import_photo": lambda params: {"result": import_linked_photo(
        _project_database_path(params), params.get("spatial_annotation_id"), _source_path(params), params.get("media_type"), params.get("expected_fingerprint"),
    )},
    "media.preview": lambda params: {"result": preview_project_media(
        _project_database_path(params), params.get("media_asset_id"), params.get("region"),
    )},
    "media.export_original": lambda params: {"result": export_media_original(
        _project_database_path(params), params.get("media_asset_id"), params.get("output_path"),
    )},
    "media.export_rendered": lambda params: {"result": export_media_rendered(
        _project_database_path(params), params.get("media_asset_id"), params.get("output_path"), params.get("options"),
    )},
    "media.export_batch": lambda params: {"result": export_media_batch(
        _project_database_path(params), params.get("media_asset_ids"), params.get("output_path"), params.get("options"),
    )},
    "analysis.query.interpret": lambda params: {"result": interpret_search_phrase(params.get("phrase"))},
    "analysis.query": lambda params: {"result": search_analyses(
        _project_database_path(params), **{key: params[key] for key in ("query", "mineral", "source", "method", "composition", "publication_year", "source_id", "sample_id", "analysis_ids", "limit", "offset") if key in params},
    )},
    "analysis.query.ids": lambda params: {"result": search_analyses(
        _project_database_path(params), ids_only=True,
        **{key: params[key] for key in ("query", "mineral", "source", "method", "composition", "publication_year", "source_id", "sample_id") if key in params},
    )},
    "project.analysis.get": _dispatch_analysis_get,
    "edit_draft.commit": lambda params: {"result": commit_edit_draft(
        _project_database_path(params), params.get("draft_id"), params.get("actor"), params.get("reason"),
    )},
    "edit_draft.save": lambda params: {"result": save_edit_draft(
        _project_database_path(params), params.get("measurement_id"), params.get("new_value", {}),
    )},
    "edit_draft.list": lambda params: {"result": list_edit_drafts(_project_database_path(params), params.get("analysis_id"))},
    "edit_draft.check": lambda params: {"result": check_edit_draft(_project_database_path(params), params.get("draft_id"))},
    "table_view.save": lambda params: {"result": save_table_view(
        _project_database_path(params), params.get("name"), params.get("columns"),
        params.get("sort"), params.get("filters"),
    )},
    "table_view.list": lambda params: {"result": list_table_views(_project_database_path(params))},
    "analysis.selection.export_xlsx": lambda params: {"result": export_selection_xlsx(
        _project_database_path(params), params.get("analysis_ids"), params.get("output_path"),
    )},
    "analysis.selection.export_csv": lambda params: {"result": export_selection_csv(
        _project_database_path(params), params.get("analysis_ids"), params.get("output_path"),
    )},
    "project.rocks.chemistry.compare": lambda p: {"result":rock_chemistry_compare.compare(_project_database_path(p),p)},
    "project.rocks.chemistry.selection": lambda p: {"result":rock_chemistry_compare.selection(_project_database_path(p),p)},
    "project.rocks.harker.preview": lambda p: {"result":rock_harker.preview(_project_database_path(p),p)},
    "project.rocks.harker.save": lambda p: {"result":rock_harker.save(_project_database_path(p),p)},
    "project.rocks.harker.origin": lambda p: {"result":rock_harker.open_origin(_project_database_path(p),p)},
    "work_group.create": lambda params: {"result": create_work_group(
        _project_database_path(params), params.get("name"), params.get("analysis_ids"),
        params.get("created_by"), params.get("description", ""),
    )},
    "work_group.list": lambda params: {"result": list_work_groups(_project_database_path(params))},
    "generation.list": lambda params: {"result": list_generations(_project_database_path(params))},
    "generation.assign": lambda params: {"result": assign_generation(
        _project_database_path(params), _string_list(params, "analysis_ids"), _string(params, "actor"),
        generation_id=params.get("generation_id"), new_name=params.get("new_name"),
    )},
    "generation.undo": lambda params: {"result": undo_generation(
        _project_database_path(params), _string(params, "operation_id"), _string(params, "actor"),
    )},
    "operation_journal.list": lambda params: {"result": list_operations(
        _project_database_path(params), category=params.get("category"), before_id=params.get("before_id"),
        limit=params.get("limit", 50),
    )},
    "operation_journal.open": lambda params: {"result": open_operation(
        _project_database_path(params), _string(params, "operation_id"),
    )},
    "operation_journal.undo": lambda params: {"result": undo_operation(
        _project_database_path(params), _string(params, "operation_id"), _string(params, "actor"),
        session_id=params.get("session_id"), hidden_analysis_ids=params.get("hidden_analysis_ids"),
    )},
    "import.inspect_source": _dispatch_import_inspect,
    "import.clean_table.classify": _dispatch_import_clean_table_classify,
    "import.preview.window": _dispatch_import_preview_window,
    "import.recipe.suggest": _dispatch_recipe_suggest,
    "import.recipe.bulk_scopes": _dispatch_recipe_bulk_scopes,
    "import.recipe.apply_bulk_unit": _dispatch_recipe_apply_bulk_unit,
    "import.recipe.bulk_ignore_scopes": _dispatch_recipe_bulk_ignore_scopes,
    "import.recipe.apply_bulk_ignore": _dispatch_recipe_apply_bulk_ignore,
    "import.recipe.revise_mapping": _dispatch_recipe_revise_mapping,
    "import.recipe.revise_mappings": _dispatch_recipe_revise_mappings,
    "import.recipe.revise_sections": _dispatch_recipe_revise_sections,
    "import.recipe.review_duplicates": _dispatch_recipe_review_duplicates,
    "import.recipe.validate": _dispatch_recipe_validate,
    "import.plan.create": _dispatch_plan_create,
    "import.plan.apply": _dispatch_plan_apply,
    "project.analyses.list": _dispatch_project_analyses_list,
    "project.mineral_identification.list": _dispatch_project_mineral_identification_list,
    "project.last_import.retract": _dispatch_project_last_import_retract,
    "source.check_linked": _dispatch_linked_source_check,
    "import.batch.rollback": _dispatch_batch_rollback,
    "import.recipe.save_revision": _dispatch_recipe_save_revision,
    "import.recipe.open_revision": _dispatch_recipe_open_revision,
    "analytical_point.create": _dispatch_analytical_point_create,
    "media.inspect_sources": _dispatch_media_inspect,
    "media.inspect_folder": lambda params: {"result": inspect_media_folder(_string(params, "folder"))},
    "media.import.plan": _dispatch_media_plan,
    "media.import.apply": _dispatch_media_apply,
    "media.import.draft.load": lambda params: {"result": load_media_import_draft(_project_database_path(params))},
    "media.import.draft.save": lambda params: {"result": save_media_import_draft(
        _project_database_path(params), _object(params, "plan"), params.get("expected_fingerprint"),
    )},
}

WORKSPACES = ImportWorkspaceStore()


def compact_workspace_review(result):
    """Lossless opt-in wire encoding for repeated measurement object keys.

    The original projection and scientific plan are never modified. The
    client restores the original object layout before rendering or searching.
    Unknown/heterogeneous measurement shapes retain the normal representation.
    """
    projection = result.get("workspace") if "workspace" in result else result
    if not isinstance(projection, dict) or not isinstance(projection.get("active"), dict):
        return result
    active = projection["active"]
    plan = active.get("plan", {})
    records = plan.get("planned_records", [])
    columns = None
    for record in records:
        for measurement in record.get("measurements", []):
            if not isinstance(measurement, dict):
                return result
            keys = tuple(measurement)
            if columns is None:
                columns = keys
            elif keys != columns:
                return result
    if not columns or "measurement_columns_v1" in plan:
        return result
    packed_plan = {**plan, "measurement_columns_v1": list(columns), "planned_records": [
        {**record, "measurements": [list(measurement.values()) for measurement in record.get("measurements", [])]}
        for record in records
    ]}
    packed = {**projection, "active": {**active, "plan": packed_plan}}
    return {**result, "workspace": packed} if "workspace" in result else packed


def _workspace_response(operation, params):
    try:
        result = WORKSPACES.command(operation, params)
    except SQLiteError as error:
        if operation != 'commit':
            raise
        raise ImportCommandError('WORKSPACE_COMMIT_FAILED',
                                 'Не удалось сохранить импорт в проект. Черновик сохранён. Проверьте проект и повторите сохранение.') from error
    if params.get("measurement_wire_format") == "columns_v1":
        result = compact_workspace_review(result)
    return {"result": result}


for _operation in ('create', 'restore', 'add_sources', 'get', 'preview_window', 'preview_formula', 'preview_sample_groups',
                   'list_recipes', 'preview_recipe',
                   'apply_decision', 'apply_bulk_decision', 'replan', 'discard', 'commit'):
    COMMANDS[f'import.workspace.{_operation}'] = lambda params, operation=_operation: _workspace_response(operation, params)


def handle_request(request: object) -> dict[str, Any]:
    if not isinstance(request, dict):
        return _error("INVALID_REQUEST", "Request must be a JSON object.")
    unexpected = sorted(set(request) - {"protocol_version", "request_id", "command", "payload"})
    if unexpected:
        return _error("INVALID_REQUEST", "Request contains unsupported envelope fields.", {"fields": unexpected})
    if "payload" not in request or not isinstance(request["payload"], dict):
        return _error("INVALID_REQUEST", "payload must be a JSON object.")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        return _error("INVALID_REQUEST", "request_id must be a non-empty string.")
    try:
        uuid.UUID(request_id)
    except ValueError:
        return _error("INVALID_REQUEST", "request_id must be a UUID.")
    envelope: dict[str, Any] = {"protocol_version": PROTOCOL_VERSION, "request_id": request_id}
    if request.get("protocol_version") != PROTOCOL_VERSION:
        return envelope | _error(
            "PROTOCOL_VERSION_UNSUPPORTED",
            "Request protocol version is not supported.",
            {"supported_protocol_version": PROTOCOL_VERSION},
        )
    command = request.get("command")
    params = request["payload"]
    if not isinstance(command, str) or command not in COMMANDS:
        return envelope | _error("UNKNOWN_COMMAND", "Command is not available.", {"command": command})
    try:
        return envelope | COMMANDS[command](params)
    except ImportCommandError as exc:
        return envelope | exc.projection()
    except ValueError as exc:
        return envelope | _error("INVALID_REQUEST", "Required command parameter is invalid.", {"parameter": str(exc)})
    except Exception:
        return envelope | _error("INTERNAL_ERROR", "Command failed unexpectedly.")


def serve(input_stream: TextIO = sys.stdin, output_stream: TextIO = sys.stdout) -> None:
    for line in input_stream:
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error("INVALID_REQUEST", "Request is not valid JSON.")
        else:
            if isinstance(request, dict) and request.get("command") == "shutdown":
                request_id = request.get("request_id")
                unexpected = sorted(set(request) - {"protocol_version", "request_id", "command", "payload"})
                if unexpected or "payload" not in request or not isinstance(request["payload"], dict):
                    response = _error("INVALID_REQUEST", "Shutdown request has an invalid envelope.")
                elif not isinstance(request_id, str) or not request_id:
                    response = _error("INVALID_REQUEST", "request_id must be a non-empty string.")
                else:
                    try:
                        uuid.UUID(request_id)
                    except ValueError:
                        response = _error("INVALID_REQUEST", "request_id must be a UUID.")
                    else:
                        response = None
                if response is None and request.get("protocol_version") != PROTOCOL_VERSION:
                    response = {
                        "protocol_version": PROTOCOL_VERSION,
                        "request_id": request_id,
                    } | _error(
                        "PROTOCOL_VERSION_UNSUPPORTED",
                        "Request protocol version is not supported.",
                        {"supported_protocol_version": PROTOCOL_VERSION},
                    )
                elif response is None:
                    response = {"protocol_version": PROTOCOL_VERSION, "request_id": request_id, "result": {"status": "shutting_down"}}
                output_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                output_stream.flush()
                return
            response = handle_request(request)
        output_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
        output_stream.flush()


if __name__ == "__main__":
    serve()
