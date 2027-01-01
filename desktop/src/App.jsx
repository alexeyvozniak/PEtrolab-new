import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSelectionHistory } from "./selectionHistory";
import { SelectionSummary } from "./SelectionSummary";
import { AnalysisPhotos } from "./AnalysisPhotos";
import { WorkspaceCheckpoints } from "./WorkspaceCheckpoints";
import { tableMemoryFromView, plotMemoryFromLayout } from "./workspaceCheckpoint";
import { sessionKey, readSession, writeSession, memoryFromSession } from "./sessionPreferences";
import { referenceConfigFromLayout } from "./referencePreferences";
import {
  CheckCircle,
  Columns,
  Database,
  File,
  FileArrowUp,
  GearSix,
  House,
  Info,
  MagnifyingGlass,
  Plus,
  SpinnerGap,
  Warning,
} from "@phosphor-icons/react";
import {
  createImportWorkspace, restoreImportWorkspace, addWorkspaceSources, applyWorkspaceDecision, discardImportWorkspace, previewWorkspaceWindow,
  commitImportWorkspace, listFormulaMethods, invokePetrolab, previewImportFormula, previewSampleGroups,
  createWorkGroup, listWorkGroups, listGenerations, assignGeneration, undoGeneration,
  listTableViews, saveTableView, listWorkspaceSnapshots, saveWorkspaceSnapshot, openWorkspaceSnapshot,
  listEditDrafts, saveEditDraft, checkEditDraft, commitEditDraft,
  pickAnalysisExportPath, exportAnalysisSelection,
  clearImportStaging,
  getProjectDatabasePath, pickExistingProject, openProjectWindow,
  getProjectOverview, getProjectAnalysis, queryProjectAnalyses, queryProjectAnalysisIds, interpretProjectSearch, saveProjectWorkPlanTask,
  listProjectSamples, listProjectPoints, getProjectSample, saveSampleContext, addSampleNote,
  createSamplePoint, listPointAnalyses, listAnalysisPhotos, setPointAnalysisLink, undoPointAnalysisLink, createManualPointAnalysis,
  pickMediaFiles, pickMediaExportPath, inspectMediaFiles, previewMediaFile, draftMediaImport, commitMediaImport,
  pickMediaFolder, inspectMediaFolder, loadMediaImportDraft, saveMediaImportDraft,
  createMediaRegion, listMediaLinks, setMediaLink, importLinkedPhoto,
  previewProjectMedia, exportMediaOriginal, exportMediaRendered, exportMediaBatch,
  reviewStatistics, runClustering, reviewGroupComparison, runGroupComparison, listCalculationRuns, openCalculationRun, saveCalculatedCluster,
  getPublicationCatalog, pickPublicationFigure, pickPublicationExportPath, preparePublication, exportPublication, capturePublicationPlot,
  capturePublicationTable, capturePublicationMedia, previewPublicationFigure,
  getPlotCatalog, getPlotData, getPointPlotData, getZoningProfile, exportZoningProfile, recordPlotVisibility, undoPlotVisibility, getProjectPlotColors, saveProjectPlotColors, getSelectionSummary, getProjectPlotPresets, saveProjectPlotPresets,
  listPlotSpecifications, openPlotSpecification, reviewPlotReferenceSpecification, savePlotSpecification, pickPlotExportPath, exportPlot,
  listReferenceDatasets, installReferenceDataset, projectReferenceData, projectReferenceDensity, queryReferenceDensityRows, exportReferenceDensity, exportReferenceData, openExternalUrl, pickReferenceBundle, previewReferenceBundle, installReferenceBundle, getReferenceFacets, getReferenceAxisQuality, getReferenceCoverage, queryReferenceRecords,
  isPetrolabDesktop,
  listProjectAnalyses,
  listProjectMineralIdentifications,
  pickImportFile, saveTourExample,
  retractLastImport,
  stageImportFile, stageClipboardImport,
} from "./desktopApi";
import { ImportWorkspace } from "./ImportWorkspace";
import { ClipboardPasteDialog } from "./ClipboardPasteDialog";
import { AnalysesWorkspace } from "./AnalysesWorkspace";
import { ProjectOverview, ProjectSearch } from "./ProjectNavigation";
import { FirstRunTour, moveTourAfter } from "./FirstRunTour";
import { TOUR_CHAPTERS } from "./firstRunTourContent";
import { PlotWorkspace } from "./PlotWorkspace";
import { ReferenceLibraryWorkspace } from "./ReferenceLibraryWorkspace";
import { referenceErrorMessage } from "./ReferenceOverlay";
import { referencePreferences } from "./referencePreferences";
import { PointPlotWorkspace } from "./PointPlotWorkspace";
import { RocksWorkspace } from "./RocksWorkspace";
import RocksNormalization from "./RocksNormalization";
import RocksIsotopes from "./RocksIsotopes";
import { SampleWorkspace } from "./SampleWorkspace";
import { MediaImport } from "./MediaWorkspace";
import { StatisticsWorkspace } from "./StatisticsWorkspace";
import { PublicationWorkspace } from "./PublicationWorkspace";
import "./styles.css";

const ANALYSES_PAGE_SIZE = 500;

const navigation = [
  [House, "Обзор", true],
  [MagnifyingGlass, "Поиск", true],
  [FileArrowUp, "Импорт", true],
  [Database, "Анализы", true],
  [Columns, "Образцы", true],
  [Database, "Породы", true],
  [Columns, "Минералы", true],
  [Columns, "Связи", true],
  [File, "Изображения", true],
  [Columns, "Построение", true],
  [Columns, "Статистика", true],
  [Columns, "Публикации", true],
];

function unwrap(response, { includeDetails = true } = {}) {
  if (!response) throw new Error("PetroLab не получил ответ от научного сервиса.");
  if (response.error) {
    const details = includeDetails && response.error.details ? Object.values(response.error.details).filter(Boolean).join(", ") : "";
    throw new Error(`${response.error.message}${details ? ` (${details})` : ""}`);
  }
  return response.result;
}

const REFERENCE_API = { list: async () => unwrap(await listReferenceDatasets()),
  install: async path => unwrap(await installReferenceDataset(path)), pick: () => pickMediaFolder(),
  project: async payload => { const response=await projectReferenceData(payload);if(response?.error){
    if(Array.isArray(response.error.details?.axes)){const error=new Error(referenceErrorMessage(response.error));error.code=response.error.code;error.details=response.error.details;throw error;}
    try{return unwrap(response);}catch(error){error.code=response.error.code;error.details=response.error.details;throw error;}
  }return unwrap(response); },
  density:async payload=>unwrap(await projectReferenceDensity(payload)), densityRows:async payload=>unwrap(await queryReferenceDensityRows(payload)),
  densityExport:async payload=>{const output_path=await pickPlotExportPath("PetroLab-reference-density.json");return output_path?unwrap(await exportReferenceDensity({...payload,output_path})):null;}, open: url => openExternalUrl(url),
  pickBundle: folder => pickReferenceBundle(folder), previewBundle:async path=>unwrap(await previewReferenceBundle(path)),
  installBundle:async (path,hash)=>unwrap(await installReferenceBundle(path,hash)), facets:async payload=>unwrap(await getReferenceFacets(payload)), axisQuality:async payload=>unwrap(await getReferenceAxisQuality(payload)),
  coverage:async payload=>unwrap(await getReferenceCoverage(payload)), query:async payload=>unwrap(await queryReferenceRecords(payload)),
  export: async payload => { const output_path = await pickPlotExportPath("PetroLab-reference-provenance.json");
    return output_path ? unwrap(await exportReferenceData({...payload,output_path})) : null; } };

async function previewFigureFile(path, sha256) {
  return unwrap(await previewPublicationFigure(path, sha256));
}

function fileName(path) {
  if (!path) return "";
  return path.split(/[\\/]/).pop();
}

function mergeStatusCounts(...counts) {
  return counts.reduce((merged, current) => {
    Object.entries(current || {}).forEach(([status, count]) => {
      merged[status] = (merged[status] || 0) + Number(count || 0);
    });
    return merged;
  }, {});
}

function appendAnalysisPage(project, page) {
  return {
    ...project,
    ...page,
    returned: project.analyses.length + page.analyses.length,
    mineral_status_counts: mergeStatusCounts(project.mineral_status_counts, page.mineral_status_counts),
    analyses: [...project.analyses, ...page.analyses],
  };
}

async function attachMineralIdentifications(path, project) {
  if (!project.analyses.length) return { ...project, mineral_status_counts: {} };
  const review = unwrap(await listProjectMineralIdentifications(path, project.returned || project.analyses.length, project.offset || 0));
  const byId = new Map((review.identifications || []).map((item) => [item.analysis_id, item]));
  return {
    ...project,
    mineral_status_counts: review.status_counts || {},
    analyses: project.analyses.map((analysis) => ({
      ...analysis,
      mineral_verification: byId.get(analysis.analysis_id) || analysis.mineral_verification,
    })),
  };
}

const previewMediaSource = async (path, region, fingerprint) => unwrap(await previewMediaFile(path, region, fingerprint));

export function App() {
  const desktopRuntimeAvailable = isPetrolabDesktop();
  const [screen, setScreen] = useState("Обзор");
  const [databasePath, setDatabasePath] = useState("");
  const [projectOpenError, setProjectOpenError] = useState(null);
  const projectUnavailable = desktopRuntimeAvailable && !databasePath;
  const canImport = desktopRuntimeAvailable && Boolean(databasePath);
  const importHint = !desktopRuntimeAvailable ? "Полный импорт доступен в установленном PetroLab Desktop"
    : projectOpenError ? "Сначала откройте совместимый проект PetroLab" : undefined;
  const [presentationKey,setPresentationKey] = useState("");
  const [presentationReady,setPresentationReady] = useState(false);
  // Read only non-scientific preferences; data-bound state remains session scoped.
  const viewMemory = useMemo(() => {
    let saved=null;
    try {saved=readSession(window.localStorage,presentationKey);} catch {}
    return memoryFromSession(saved);
  }, [databasePath,presentationKey]);
  const rocksSession = useMemo(() => ({}), [databasePath]);
  const plotPreviewMemory = useMemo(() => ({ views: new Map() }), [viewMemory]);
  const [project, setProject] = useState({ total: 0, returned: 0, offset: 0, has_more: false, source_count: 0, import_batch_count: 0, latest_import: null, analyses: [] });
  const [selectedAnalysisIds, setSelectedAnalysisIds, undoSelection, redoSelection] = useSelectionHistory();
  const [shortcutHelp, setShortcutHelp] = useState(false);
  const [tour, setTour] = useState(null);
  const tourStep = tour ? TOUR_CHAPTERS[tour.chapter].steps[tour.index] : null;
  const updateBasicTour = (completed, destination) => setTour(current => {
    if (!current || current.chapter !== 0) return current;
    const index = moveTourAfter(current.index, completed, destination);
    return index === current.index ? current : { ...current, index };
  });
  const tourTrigger = useRef(null);
  const menuButton = useRef(null);
  const menu = useRef(null);
  const [compact, setCompact] = useState(() => window.matchMedia?.("(max-width: 700px)").matches ?? false);
  useEffect(() => {
    const media = window.matchMedia?.("(max-width: 700px)");
    const resize = () => setCompact(media.matches);
    media?.addEventListener?.("change", resize);
    return () => media?.removeEventListener?.("change", resize);
  }, []);
  const startTour = () => setTour({ chapter: 0, index: 0 });
  const closeTour = () => {
    setTour(null);
    requestAnimationFrame(() => tourTrigger.current?.focus());
  };
  const [summaryRequest,setSummaryRequest] = useState(null);
  const [photoAnalysisId,setPhotoAnalysisId]=useState("");
  const openPhotos=id=>setPhotoAnalysisId(id);
  const [checkpointOpen,setCheckpointOpen]=useState(false);
  const [checkpointEpoch,setCheckpointEpoch]=useState(0);
  const openSummary = () => setSummaryRequest([...selectedAnalysisIds]);
  const [commandPalette, setCommandPalette] = useState(false);
  const [commandQuery, setCommandQuery] = useState("");
  useEffect(() => {
    const handle = event => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setShortcutHelp(false);
        setCommandQuery("");
        setCommandPalette(current => !current);
      } else if (event.key === "F1") {
        event.preventDefault();
        setCommandPalette(false);
        setShortcutHelp(current => !current);
      } else if (commandPalette && event.key === "Escape") {
        event.preventDefault();
        setCommandPalette(false);
      } else if (shortcutHelp && event.key === "Escape") {
        event.preventDefault();
        setShortcutHelp(false);
      } else if (!shortcutHelp && !commandPalette && !event.defaultPrevented && !event.isComposing
          && (event.ctrlKey || event.metaKey) && !event.altKey
          && ["Анализы", "Построение"].includes(screen)
          && !event.target.closest?.("input, textarea, select, [contenteditable], [role=dialog], form")) {
        if (event.key.toLowerCase() === "z") {
          event.preventDefault();
          if (event.shiftKey) redoSelection(); else undoSelection();
        }
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [screen, shortcutHelp, commandPalette, undoSelection, redoSelection]);
  const [navigationAnalysis, setNavigationAnalysis] = useState(null);
  const [navigationDraftId, setNavigationDraftId] = useState("");
  const [navigationSampleId, setNavigationSampleId] = useState("");
  const [searchSeed, setSearchSeed] = useState(null);
  const [pointLinkScope, setPointLinkScope] = useState(null);
  const [publicationItems, setPublicationItems] = useState([]);
  const [publicationName, setPublicationName] = useState("");
  const [publicationSettings, setPublicationSettings] = useState({ profile: "neutral", width: 90 });
  const [plotInputIds, setPlotInputIds] = useState(null);
  const [pointPlot, setPointPlot] = useState(null);
  const [hiddenSourceIds, setHiddenSourceIds] = useState([]);
  const [hiddenAnalysisIds, setHiddenAnalysisIds] = useState([]);
  const [visibilitySessionId, setVisibilitySessionId] = useState(() => crypto.randomUUID());
  const [visibilityOperation, setVisibilityOperation] = useState(null);
  const [workspace, setWorkspace] = useState(null);
  const [sourceIssues, setSourceIssues] = useState([]);
  const [focusedIssueKey, setFocusedIssueKey] = useState("");
  const [semanticTools, setSemanticTools] = useState({ actions: [], analytes: [] });
  const [sourcePath, setSourcePath] = useState("");
  const [sourceDisplayPath, setSourceDisplayPath] = useState("");
  const [inspection, setInspection] = useState(null);
  const [recipe, setRecipe] = useState(null);
  const [bulkUnitScopes, setBulkUnitScopes] = useState([]);
  const [bulkIgnoreScopes, setBulkIgnoreScopes] = useState([]);
  const [plan, setPlan] = useState(null);
  const [blockPreviews, setBlockPreviews] = useState({});
  const [cleanClassification, setCleanClassification] = useState(null);
  const [detailedReview, setDetailedReview] = useState(false);
  const [blockDraftDirty, setBlockDraftDirty] = useState(false);
  const [mappingDraftDirty, setMappingDraftDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [clipboardPasteOpen, setClipboardPasteOpen] = useState(false);
  const [activity, setActivity] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(()=>{
    if(!presentationReady || !presentationKey || busy || blockDraftDirty || mappingDraftDirty)return;
    const persist=()=>{
      try {writeSession(window.localStorage,presentationKey,{screen,...viewMemory});} catch {}
    };
    // Coalesce scroll, resize and navigation changes; synchronous flush on close.
    const interval=window.setInterval(persist,1000);
    window.addEventListener("pagehide",persist);
    return ()=>{window.clearInterval(interval);window.removeEventListener("pagehide",persist);persist();};
  },[presentationReady,presentationKey,screen,viewMemory,busy,blockDraftDirty,mappingDraftDirty]);

  const refreshAnalyses = useCallback(async (path = databasePath) => {
    if (!path) return;
    const listed = unwrap(await listProjectAnalyses(path, ANALYSES_PAGE_SIZE, 0));
    setProject(await attachMineralIdentifications(path, listed));
    setNavigationAnalysis(null);
  }, [databasePath]);

  const loadMoreAnalyses = useCallback(async () => {
    if (!databasePath || busy || !project.has_more) return;
    setBusy(true);
    setActivity("Загружаю следующую страницу анализов…");
    try {
      const next = unwrap(await listProjectAnalyses(databasePath, ANALYSES_PAGE_SIZE, project.analyses.length));
      const enriched = await attachMineralIdentifications(databasePath, next);
      setProject((current) => appendAnalysisPage(current, enriched));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  }, [busy, databasePath, project.analyses.length, project.has_more]);

  const plannedMeasurementCount = plan?.summary?.planned_measurement_count
    ?? plan?.planned_records?.reduce((total, record) => total + record.measurements.length, 0)
    ?? 0;
  // Readiness and scientific review requirements are service-owned projections.
  const duplicateReviewRequired = sourceIssues.some((issue) => issue.code === "DUPLICATE_REVIEW_REQUIRED" && issue.blocking);
  const visibleRecipeWarnings = sourceIssues;
  const unresolvedReviewCount = sourceIssues.filter((issue) => issue.blocking && ["UNIT_REQUIRES_REVIEW", "UNMAPPED_FIELD_REQUIRES_REVIEW"].includes(issue.code)).length;

  const canSaveImport = Boolean(
    plan
    && workspace?.readiness.ready_to_commit
    && !blockDraftDirty
    && !mappingDraftDirty
    && !duplicateReviewRequired,
  );


  const receiveWorkspace = useCallback(async (result, detailed = false) => {
    const { session, active } = result;
    // Publish the accepted revision before preview I/O: a failed preview must
    // not leave the client using a stale revision after a successful decision.
    setWorkspace({ ...session, duplicate_comparison: result.duplicate_comparison });
    setBlockPreviews({});
    const source = session.sources.find((item) => item.source_id === session.active_source_id);
    setSourcePath(source.staged_path);
    setSourceDisplayPath(source.original_display_path);
    setInspection(active.inspection);
    setRecipe(active.recipe);
    setSourceIssues(active.issues);
    setSemanticTools({ actions: active.semantic_actions || [], analytes: active.canonical_analytes || [], mineralScopes: active.mineral_acceptance_scopes || [], formulaAcceptances: active.formula_acceptances || [], records: active.plan.planned_records || [], samples: active.project_samples });
    setBulkUnitScopes(active.bulk_unit_scopes);
    setBulkIgnoreScopes(active.bulk_ignore_scopes);
    setPlan(active.plan);
    setCleanClassification(active.classification);
    setDetailedReview(detailed || session.sources.length > 1 || active.classification.mode !== "clean_table_fast");
    setBlockDraftDirty(false);
    setMappingDraftDirty(false);
    // Only one physical table is visible at a time. Load its rows now;
    // selecting any other block requests that block from the same workspace.
    const section = active.recipe.sections.find(item => item.block_id === session.active_block_id)
      || active.recipe.sections.find(item => item.enabled !== false) || active.recipe.sections[0];
    if (section) {
      const preview = unwrap(await previewWorkspaceWindow(session.workspace_id, source.source_id,
        section.sheet_name, Math.max(1, section.header_row), 12, 0, 18));
      setBlockPreviews({ [section.block_id]: { ...preview, workspace_id: session.workspace_id,
        source_id: source.source_id, source_path: source.staged_path } });
    }
  }, []);

  useEffect(() => {
    if (!desktopRuntimeAvailable) return undefined;
    let cancelled = false;
    setBusy(true);
    (async () => {
      let path = "", opened = false;
      try {
        path = await getProjectDatabasePath();
        if (cancelled) return;
        const result = unwrap(await listProjectAnalyses(path, ANALYSES_PAGE_SIZE, 0));
        if (cancelled) return;
        const enriched = await attachMineralIdentifications(path, result);
        if (cancelled) return;
        // The database's identity, not its path, isolates local presentation state.
        const overview = unwrap(await getProjectOverview(path));
        if (cancelled) return;
        const key = sessionKey(overview?.project_id);
        let saved = null;
        try { saved = readSession(window.localStorage, key); } catch {}
        // A default filename can refer to an incompatible older project. Do not
        // expose it to staging, navigation or child queries before validation.
        opened = true;
        setDatabasePath(path);
        setPresentationKey(key);
        setProject(enriched);
        const restored = unwrap(await restoreImportWorkspace(path));
        if (!cancelled && restored.workspace) {
          setScreen("Импорт");
          await receiveWorkspace(restored.workspace);
          if (!cancelled) setSuccess("Черновик импорта восстановлен.");
        } else if (!cancelled && saved && (saved.screen!=="Анализы" || enriched.total>0)) {
          setScreen(saved.screen);
        }
        if(!cancelled)setPresentationReady(true);
      } catch (caught) {
        if (cancelled) return;
        const message = caught instanceof Error ? caught.message : String(caught);
        if (!opened) setProjectOpenError({ path, message });
        else setError(message);
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => { cancelled = true; };
  }, [desktopRuntimeAvailable, receiveWorkspace]);

  const resetImportState = () => {
    setWorkspace(null);
    setSourceIssues([]);
    setSourcePath("");
    setSourceDisplayPath("");
    setInspection(null);
    setRecipe(null);
    setPlan(null);
    setBlockPreviews({});
    setBulkUnitScopes([]);
    setBulkIgnoreScopes([]);
    setCleanClassification(null);
    setDetailedReview(false);
    setBlockDraftDirty(false);
    setMappingDraftDirty(false);
  };

  const openExistingProject = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const path = await pickExistingProject();
      if (!path) return;
      unwrap(await getProjectOverview(path, true));
      await openProjectWindow(path);
      setSuccess("Проект открывается в отдельном окне.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  const chooseFile = async () => {
    if (!canImport || busy || blockDraftDirty || mappingDraftDirty) return;
    setBusy(true);
    setActivity("1/4 · Выберите файл…");
    setError("");
    setSuccess("");
    let newlyStaged = "";
    let accepted = false;
    try {
      const selectedPath = await pickImportFile();
      if (!selectedPath) return;
      setActivity("2/4 · Копирую файл в рабочую область PetroLab…");
      const selected = await stageImportFile(selectedPath);
      newlyStaged = selected.local_path;
      setActivity("3/4 · Распознаю таблицу и проверяю план импорта…");
      const sources = [{ staged_path: newlyStaged, original_display_path: selected.original_path || selectedPath }];
      const result = unwrap(await (workspace
        ? addWorkspaceSources(workspace.workspace_id, workspace.draft_revision, sources)
        : createImportWorkspace(sources, databasePath)));
      accepted = true;
      setActivity("4/4 · Открываю предпросмотр исходной таблицы…");
      await receiveWorkspace(result);
      setScreen("Импорт");
      updateBasicTour(["file"], "review");
    } catch (caught) {
      if (newlyStaged && !accepted) clearImportStaging(newlyStaged).catch(() => {});
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };

  const startClipboardImport = () => {
    if (!canImport || busy || blockDraftDirty || mappingDraftDirty) return;
    setScreen("Импорт");
    setClipboardPasteOpen(true);
  };

  const chooseClipboard = async (text) => {
    if (!canImport || busy || blockDraftDirty || mappingDraftDirty) return;
    setBusy(true);
    setActivity("Сохраняю отображаемые значения как локальную копию…");
    setError("");
    setSuccess("");
    let newlyStaged = "";
    let accepted = false;
    try {
      const selected = await stageClipboardImport(text);
      newlyStaged = selected.local_path;
      const sources = [{ staged_path: newlyStaged, original_display_path: selected.original_path }];
      const result = unwrap(await (workspace
        ? addWorkspaceSources(workspace.workspace_id, workspace.draft_revision, sources)
        : createImportWorkspace(sources, databasePath)));
      accepted = true;
      setClipboardPasteOpen(false);
      await receiveWorkspace(result);
      setScreen("Импорт");
    } catch (caught) {
      if (newlyStaged && !accepted) clearImportStaging(newlyStaged).catch(() => {});
      if (!accepted) throw caught;
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };

  const decide = async (decision, sourceId = workspace?.active_source_id, bulk = false) => {
    if (busy || !workspace) return;
    setBusy(true);
    setActivity(decision.kind === "activate" ? "1/2 · Проверяю выбранный лист…" : "1/2 · Проверяю и сохраняю решение…");
    setError("");
    setSuccess("");
    try {
      const activeFingerprint = workspace.plans?.find(item => item.source_id === sourceId)?.plan_fingerprint;
      const knownPlan = decision.kind === "activate" && sourceId === workspace.active_source_id && plan && activeFingerprint
        ? { reference: { source_id: sourceId, plan_fingerprint: activeFingerprint }, plan } : null;
      const result = unwrap(await applyWorkspaceDecision(workspace.workspace_id, workspace.draft_revision, sourceId, decision, bulk, knownPlan));
      setActivity("2/2 · Загружаю предпросмотр таблицы…");
      await receiveWorkspace(result, true);
      if (decision.kind !== "activate") setSuccess("Решение сохранено в этой очереди. Исходный файл не изменён.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };

  const applySections = (decisions) => decide({ kind: "sections", decisions });
  const applyMappings = (decisions) => decide({ kind: "mappings", decisions });
  const applyBulkUnit = (bulkScopeId, unit) => decide({ kind: "unit", bulk_scope_id: bulkScopeId, unit }, undefined, true);
  const applyBulkIgnore = (bulkScopeId) => decide({ kind: "ignore", bulk_scope_id: bulkScopeId }, undefined, true);
  const keepAllDuplicateCandidates = () => decide({ kind: "duplicates" });
  const openDetailedReview = () => setDetailedReview(true);
  const selectWorkspaceSource = (sourceId, blockId, issueKey = "") => {
    if (blockDraftDirty || mappingDraftDirty) return;
    setFocusedIssueKey(issueKey);
    return decide({ kind: "activate", block_id: blockId }, sourceId);
  };
  const toggleWorkspaceSource = (source) => {
    if (blockDraftDirty || mappingDraftDirty) return;
    return decide({ kind: "source_inclusion", included: !source.included,
      reason: "Исключено пользователем из текущей очереди" }, source.source_id);
  };

  const commitImport = async () => {
    if (busy || !canSaveImport || !databasePath || !workspace) return;
    setBusy(true);
    setError("");
    setSuccess("");
    setActivity("1/3 · Проверяю очередь и сохраняю импорт в проект…");
    try {
      const result = unwrap(await commitImportWorkspace(workspace.workspace_id, workspace.draft_revision));
      // Commit has succeeded. Never offer a second apply if refresh/cleanup fails.
      resetImportState();
      setSuccess(`Импорт сохранён: ${result.analysis_count} Analysis, ${result.measurement_count} Measurement.`);
      setActivity("2/3 · Убираю временные копии…");
      await Promise.all(result.staged_paths.map((path) => clearImportStaging(path).catch(() => {})));
      setActivity("3/3 · Обновляю список анализов…");
      await refreshAnalyses(databasePath);
      setScreen("Анализы");
      updateBasicTour(["file", "review"], "selection");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };

  const retractLatest = async () => {
    if (busy || !databasePath || !project.latest_import) return;
    const latest = project.latest_import;
    const confirmed = window.confirm(
      `Отменить последний импорт «${latest.source_name}» (${latest.analysis_count} Analysis)?\n\nДанные исчезнут из активного проекта, но история импорта сохранится для воспроизводимости.`,
    );
    if (!confirmed) return;
    setBusy(true);
    setActivity("Отменяю последний импорт…");
    setError("");
    setSuccess("");
    try {
      const result = unwrap(await retractLastImport(databasePath, "user_retracted_from_analyses"));
      await refreshAnalyses(databasePath);
      setSuccess(`Импорт «${result.source_name}» отменён: ${result.analysis_count} Analysis убраны из активного проекта.`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };


  const startNewImport = () => {
    if (!canImport || busy) return;
    setScreen("Импорт");
    if (!workspace) chooseFile();
  };

  const cancelImport = async () => {
    if (busy || !workspace) return;
    if (!window.confirm("Закрыть очередь и сбросить решения по файлам? Исходники и сохранённые анализы останутся.")) return;
    setBusy(true);
    try {
      const discarded = unwrap(await discardImportWorkspace(workspace.workspace_id, workspace.draft_revision));
      resetImportState();
      await Promise.all(discarded.staged_paths.map((path) => clearImportStaging(path).catch(() => {})));
      setError("");
      setSuccess("");
    } catch (caught) {
      setError(caught.message);
    } finally { setBusy(false); }
  };

  const goTo = (label, enabled) => {
    if (!enabled || (label === "Минералы" ? referenceNavigationBlocked : blockedNavigation)) return;
    setError("");
    if (label === "Построение") {
      if (pointPlot || viewMemory.plot.opened) setScreen("Построение");
      else openPlots();
      return;
    }
    if (label === "Поиск") setSearchSeed(null);
    if (label === "Образцы") setNavigationSampleId("");
    setScreen(label);
  };
  const openPlots = (ids = selectedAnalysisIds, preview) => {
    if (busy || !databasePath) return;
    const next = ids.length ? [...ids] : null;
    if (JSON.stringify(next) !== JSON.stringify(plotInputIds)) {
      // A deliberately new input does not inherit layers or zoom from the old input.
      Object.assign(viewMemory.plot, { panels: [], layers: [], views: new Map(), scrollTop: 0, scrollLeft: 0, photoView: null });
      setPlotInputIds(next);
    }
    if (preview) {
      const { panels, savedColors, colorMode, schemeColors, schemeRevision, shape } = preview;
      Object.assign(viewMemory.plot, { panels, savedColors, colorMode, schemeColors, schemeRevision, shape,
        schemeLoaded: true, layers: [], views: new Map(preview.views), scrollTop: 0, scrollLeft: 0, photoView: null });
    }
    setPointPlot(null);
    viewMemory.plot.opened = true;
    setScreen("Построение");
    updateBasicTour(["plot"], "axes");
  };
  const pointPlotFromLayout = layout => ({ key: crypto.randomUUID(), name: "",
    points: layout.input.analytical_point_ids.map(analytical_point_id => ({ analytical_point_id })),
    panels: layout.panels.map(({ id, kind, axes, point_bindings }) => ({ id, kind, point_bindings,
      axes: axes.map(({ scale, manual_range, ...axis }) => axis) })),
  });
  const openPointPlots = points => {
    setPointPlot({ points, key: crypto.randomUUID(), name: "", panels: [] });
    setScreen("Построение");
  };
  const pointPlotKey = pointPlot?.key;
  const updatePointPlot = useCallback(update => setPointPlot(current =>
    current && current.key === pointPlotKey ? update(current) : current), [pointPlotKey]);
  const togglePlotSource = (id) => {
    setHiddenSourceIds((current) => current.includes(id)
      ? current.filter((value) => value !== id)
      : [...current, id]);
  };
  const isolatePlotSource = (id, sourceIds) => {
    const scope = new Set(sourceIds);
    setHiddenSourceIds(current => {
      const hidden = new Set(current);
      const alreadyIsolated = !hidden.has(id) && sourceIds.every(value => value === id || hidden.has(value));
      return [...current.filter(value => !scope.has(value)),
        ...(alreadyIsolated ? [] : sourceIds.filter(value => value !== id))];
    });
  };
  const loadPresets = useCallback(async () => unwrap(await getProjectPlotPresets(databasePath)), [databasePath]);
  const savePresets = useCallback(async (preferences,revision) => unwrap(await saveProjectPlotPresets(databasePath,preferences,revision)), [databasePath]);
  const loadColorScheme = useCallback(async () => unwrap(await getProjectPlotColors(databasePath)),[databasePath]);
  const saveColorScheme = useCallback(async (scheme,revision) => unwrap(await saveProjectPlotColors(databasePath,scheme,revision)),[databasePath]);
  const loadPlotCatalog = useCallback(async (includeCategories = false, includeFormula = false) => unwrap(await getPlotCatalog(databasePath, plotInputIds, includeCategories, includeFormula)), [databasePath, plotInputIds]);
  const loadPreviewPlotCatalog = useCallback(async (ids, includeCategories = false) =>
    unwrap(await getPlotCatalog(databasePath, ids, includeCategories)), [databasePath]);
  const loadPlotAnalysis = useCallback(async id => unwrap(await getProjectAnalysis(databasePath, id)), [databasePath]);
  const loadPlotSelection = useCallback(async (analysisIds, offset, limit) =>
    unwrap(await queryProjectAnalyses(databasePath, { analysis_ids: analysisIds, offset, limit })), [databasePath]);
  const loadPlotLayouts = useCallback(async () => unwrap(await listPlotSpecifications(databasePath)), [databasePath]);
  const savePlotFigure = async (svg, options) => {
    const destination = await pickPlotExportPath(options.name);
    return destination ? unwrap(await exportPlot(svg, options, destination)).output_path : null;
  };
  const addPlotPublication = (capture, caption) => addPublicationItem(
    () => capturePublicationPlot(databasePath, capture, caption), `${capture.name}.${capture.format}`, capture.format,
  );
  const loadCheckpoints=async()=>{
    const [snapshots,tables,plots]=await Promise.all([listWorkspaceSnapshots(databasePath),listTableViews(databasePath),listPlotSpecifications(databasePath)]);
    const tableCatalog=unwrap(tables);
    return {snapshots:unwrap(snapshots),tables:tableCatalog.views.filter(view=>view.data_universe_fingerprint===tableCatalog.data_universe_fingerprint),plots:unwrap(plots)};
  };
  const restoreCheckpoint=async id=>{
    const result=unwrap(await openWorkspaceSnapshot(databasePath,id));
    if(!result.snapshot)throw new Error((result.migration_report||[]).map(item=>item.reason).join(" · ")||"Состояние несовместимо с проектом.");
    const state=result.snapshot;
    if(state.plot_specification_ids.length>1||!["overview","analyses","plotting"].includes(state.active_surface)||state.active_calculation_run_id||state.source_visibility.length||
       state.data_universe.dataset_ids.length||state.data_universe.work_group_ids.length||state.data_universe.analysis_ids.length)
      throw new Error("Это состояние содержит компоненты, пока недоступные в интерфейсе восстановления.");
    if(state.active_surface==="plotting"&&!state.plot_specification_ids.length)throw new Error("Не сохранена раскладка диаграмм.");
    if(state.active_surface==="analyses"&&!state.table_view_id)throw new Error("Не сохранено представление таблицы.");
    let table=null,layout=null,plot=null;
    let tableProject = project;
    if(state.table_view_id){
      const catalog=unwrap(await listTableViews(databasePath));
      const view=catalog.views.find(item=>item.id===state.table_view_id&&item.data_universe_fingerprint===catalog.data_universe_fingerprint);
      if(!view)throw new Error("Представление таблицы изменилось.");
      if (project.has_more) {
        const first = unwrap(await listProjectAnalyses(databasePath, ANALYSES_PAGE_SIZE, 0));
        tableProject = await attachMineralIdentifications(databasePath, first);
        while (tableProject.has_more) {
          const page = unwrap(await listProjectAnalyses(databasePath, ANALYSES_PAGE_SIZE, tableProject.analyses.length));
          if (!page.analyses.length || page.total !== first.total) throw new Error("Состав проекта изменился при загрузке анализов.");
          tableProject = appendAnalysisPage(tableProject, await attachMineralIdentifications(databasePath, page));
        }
        const currentCatalog = unwrap(await listTableViews(databasePath));
        if (currentCatalog.data_universe_fingerprint !== catalog.data_universe_fingerprint ||
            new Set(tableProject.analyses.map(({ analysis_id }) => analysis_id)).size !== first.total) {
          throw new Error("Состав проекта изменился при загрузке анализов.");
        }
      }
      table=tableMemoryFromView(view,tableProject);
    }
    if(state.plot_specification_ids.length){
      const [saved, projectScheme] = await Promise.all([
        openPlotSpecification(databasePath, state.plot_specification_ids[0]), loadColorScheme(),
      ]);
      layout = unwrap(saved);
      if (layout.input.kind !== "analytical_point_snapshot") plot = plotMemoryFromLayout(layout, projectScheme);
    }
    // No view mutation before every referenced component was successfully read.
    if(table)Object.assign(viewMemory.table,table);
    if (tableProject !== project) setProject(tableProject);
    if(layout){
      if (plot) Object.assign(viewMemory.plot,plot);
      setPointPlot(plot ? null : pointPlotFromLayout(layout));
      setPlotInputIds(layout.input.analysis_ids);
      setHiddenAnalysisIds(layout.hidden_analysis_ids||[]);
      setHiddenSourceIds(layout.hidden_source_ids||[]);
      setVisibilityOperation(null);setVisibilitySessionId(crypto.randomUUID());
    }
    setNavigationAnalysis(null);setNavigationDraftId("");
    setSelectedAnalysisIds(state.selection_restore_policy==="clear"?[]:state.selection_analysis_ids);
    setCheckpointEpoch(value=>value+1);
    setScreen({overview:"Обзор",analyses:"Анализы",plotting:"Построение"}[state.active_surface]);
    setSuccess("Рабочее состояние «"+state.name+"» восстановлено.");
  };
  const restorePlotLayout = async (id, reviewedDraft = null) => {
    const layout = reviewedDraft || unwrap(await openPlotSpecification(databasePath, id));
    const grouped = layout.input.kind === "analytical_point_snapshot";
    if (!grouped) referenceConfigFromLayout(layout); // Validate before applying saved input/visibility state.
    if (!grouped && pointPlot) {
      Object.assign(viewMemory.plot, plotMemoryFromLayout(layout, await loadColorScheme()));
    }
    setPointPlot(grouped ? pointPlotFromLayout(layout) : null);
    setPlotInputIds(layout.input.analysis_ids);
    const scope = new Set(layout.input.analysis_ids);
    const sources = new Set(layout.legend.entries.map(({ value }) => value));
    setHiddenAnalysisIds((current) => [...current.filter((analysisId) => !scope.has(analysisId)), ...layout.hidden_analysis_ids]);
    setVisibilityOperation(null);
    setVisibilitySessionId(crypto.randomUUID());
    setHiddenSourceIds((current) => [...current.filter((sourceId) => !sources.has(sourceId)), ...layout.hidden_source_ids]);
    return layout;
  };
  const loadPointPlotCatalog = useCallback(async (ids, includeCategories = false, includeFormula = false) =>
    unwrap(await getPlotCatalog(databasePath, ids, includeCategories, includeFormula)), [databasePath]);
  const loadPointProjection = useCallback(async panel =>
    unwrap(await getPointPlotData(databasePath, panel, hiddenAnalysisIds, hiddenSourceIds)),
  [databasePath, hiddenAnalysisIds, hiddenSourceIds]);
  const loadScopedPlotData = useCallback(async (ids, kind, axes, layers, normalization) =>
    unwrap(await getPlotData(databasePath, ids, kind, axes, hiddenAnalysisIds, hiddenSourceIds, layers, normalization)),
  [databasePath, hiddenAnalysisIds, hiddenSourceIds]);
  const loadPlotData = useCallback((kind, axes, layers, normalization) =>
    loadScopedPlotData(plotInputIds, kind, axes, layers, normalization), [loadScopedPlotData, plotInputIds]);
  const applyVisibilityEntry = ({ parameters: { analysis_ids: ids, hidden } }) => {
    const scope = new Set(ids);
    setHiddenAnalysisIds((current) => hidden ? [...new Set([...current, ...ids])] : current.filter((id) => !scope.has(id)));
  };
  const setPlotVisibility = async (ids, hidden) => {
    if (busy || !databasePath) return;
    const changed = ids.filter((id) => hidden !== hiddenAnalysisIds.includes(id));
    if (!changed.length) return;
    setBusy(true);
    setError("");
    try {
      const entry = unwrap(await recordPlotVisibility(databasePath, changed, hidden, visibilitySessionId));
      applyVisibilityEntry(entry);
      setVisibilityOperation(entry);
    } catch (caught) {
      setError(caught.message);
    } finally {
      setBusy(false);
    }
  };
  const undoVisibility = async () => {
    if (busy || !databasePath || !visibilityOperation) return;
    setBusy(true);
    setError("");
    try {
      const entry = unwrap(await undoPlotVisibility(databasePath, visibilityOperation.id, visibilitySessionId, hiddenAnalysisIds));
      applyVisibilityEntry(entry);
      setVisibilityOperation(null);
    } catch (caught) {
      setError(caught.message);
    } finally {
      setBusy(false);
    }
  };

  const loadOverview = useCallback(async () => databasePath ? unwrap(await getProjectOverview(databasePath)) : null, [databasePath]);
  const loadStatisticsGroups = useCallback(async () => databasePath ? unwrap(await listWorkGroups(databasePath)) : { groups: [] }, [databasePath]);
  const loadStatisticsRuns = useCallback(async () => databasePath ? unwrap(await listCalculationRuns(databasePath)) : [], [databasePath]);
  const loadPublication = useCallback(async () => databasePath ? unwrap(await getPublicationCatalog(databasePath))
    : { groups: [], layouts: [], runs: [] }, [databasePath]);
  const loadSamples = useCallback(async (includeThinSections = false) =>
    databasePath ? unwrap(await listProjectSamples(databasePath, includeThinSections)) : [], [databasePath]);
  const loadPointRegistry = useCallback(async (filters) => unwrap(await listProjectPoints(databasePath, filters)), [databasePath]);
  const loadSample = useCallback(async (id) => unwrap(await getProjectSample(databasePath, id)), [databasePath]);
  const loadPhotoPlotLinks=useCallback(async id=>unwrap(await listAnalysisPhotos(databasePath,id)),[databasePath]);
  const loadZoningProfile=useCallback(async request=>unwrap(await getZoningProfile(databasePath,request)),[databasePath]);
  const saveZoningFigure=useCallback(async request=>{
    const path=await pickPlotExportPath("PetroLab-zoning-profile.pdf");
    return path ? unwrap(await exportZoningProfile(databasePath,request,path)).output_path : null;
  },[databasePath]);
  const previewPhotoPlot=useCallback(async (id,region)=>unwrap(await previewProjectMedia(databasePath,id,region)),[databasePath]);
  const loadPointAnalyses = useCallback(async (id) => unwrap(await listPointAnalyses(databasePath, id)), [databasePath]);
  const loadMediaLinks = useCallback(async (id) => unwrap(await listMediaLinks(databasePath, id)), [databasePath]);
  const loadMediaDraft = useCallback(async () => unwrap(await loadMediaImportDraft(databasePath)), [databasePath]);
  const queryProject = useCallback(async (query) => databasePath
    ? unwrap(await queryProjectAnalyses(databasePath, query)) : { analyses: [], total: 0, has_more: false }, [databasePath]);
  const saveWorkGroup = async (metadata) => unwrap(await createWorkGroup(databasePath, metadata));
  const generationActions = {
    list: async () => unwrap(await listGenerations(databasePath)),
    assign: async (value) => {
      const entry = unwrap(await assignGeneration(databasePath, value));
      await refreshAnalyses().catch((caught) => setError(caught.message));
      return entry;
    },
    undo: async (id, actor) => {
      unwrap(await undoGeneration(databasePath, id, actor));
      await refreshAnalyses().catch((caught) => setError(caught.message));
    },
  };
  const openSearchSource = (source) => {
    setSearchSeed({ source: source.source_name, source_id: source.source_id });
    setScreen("Поиск");
  };
  const openSampleAnalyses = (sample, source) => {
    setSearchSeed({ sample_id: sample.sample_id, sample_label: sample.sample_name,
      ...(source ? { source: source.source_name, source_id: source.source_id } : {}) });
    setScreen("Поиск");
  };
  const openSearchSample = (sampleId) => {
    setError("");
    setNavigationSampleId(sampleId);
    setScreen("Образцы");
  };
  const openSearchAnalysis = async (id, editDraft = false) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const analysis = unwrap(await getProjectAnalysis(databasePath, id));
      setNavigationAnalysis(analysis);
      setNavigationDraftId(editDraft ? id : "");
      setScreen("Анализы");
    } catch (caught) {
      setError(caught.message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (screen !== "Связи") setPointLinkScope(null);
    if (screen !== "Анализы") setNavigationDraftId("");
  }, [screen]);

  const beginSearchPointLink = async (analysisIds) => {
    setBusy(true);
    setError("");
    try {
      const first = unwrap(await getProjectAnalysis(databasePath, analysisIds[0]));
      const sampleId = first.sample_association?.sample_id;
      if (!sampleId) throw new Error("Для массовой привязки отметьте анализы одного физического образца.");
      const sampleScope = unwrap(await queryProjectAnalysisIds(databasePath, { sample_id: sampleId }));
      const activeIds = new Set(sampleScope.analysis_ids);
      if (!analysisIds.every((id) => activeIds.has(id))) {
        throw new Error("Отмеченные анализы должны быть доступны и относиться к одному физическому образцу.");
      }
      setPointLinkScope({ sampleId, analysisIds: [...analysisIds] });
      setScreen("Связи");
    } catch (caught) {
      setError(caught.message);
    } finally {
      setBusy(false);
    }
  };
  const openOverviewGroup = async (id) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const { groups } = unwrap(await listWorkGroups(databasePath));
      const entry = groups.find(({ group }) => group.id === id);
      if (!entry) throw new Error("Рабочая группа недоступна.");
      const unavailable = new Set(entry.unavailable_analysis_ids);
      setSelectedAnalysisIds(entry.group.analysis_ids.filter((analysisId) => !unavailable.has(analysisId)));
      setNavigationAnalysis(null);
      setSuccess(`Открыта группа «${entry.group.name}»${unavailable.size ? ` · недоступно: ${unavailable.size}` : ""}.`);
      setScreen("Анализы");
    } catch (caught) {
      setError(caught.message);
    } finally {
      setBusy(false);
    }
  };

  const exportSelection = async (format) => {
    if (busy || !databasePath || !selectedAnalysisIds.length) return;
    const ids = [...selectedAnalysisIds];
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const destination = await pickAnalysisExportPath(format);
      if (!destination) return;
      setActivity(`Выгружаю отбор в ${format.toUpperCase()}…`);
      const result = unwrap(await exportAnalysisSelection(databasePath, ids, destination, format));
      setSuccess(`Экспортировано анализов: ${result.analysis_count}. ${result.output_path}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setActivity("");
      setBusy(false);
    }
  };

  const addPublicationItem = async (capture, label, format) => {
    if (publicationItems.length >= 24) throw new Error("В пакете уже 24 материала.");
    const item = unwrap(await capture());
    setPublicationItems((current) => current.some(({ id }) => id === item.id) ? current : [...current, {
      ...item, draft_id: crypto.randomUUID(), label, format,
    }]);
    setScreen("Публикации");
  };

  const publishSelection = async () => {
    if (busy || !databasePath || !selectedAnalysisIds.length) return;
    setBusy(true);
    setError("");
    try {
      await addPublicationItem(() => capturePublicationTable(databasePath, selectedAnalysisIds), "Таблица отбора · XLSX");
    } catch (caught) {
      setError(caught.message || String(caught));
    } finally {
      setBusy(false);
    }
  };

  const blockedNavigation = busy || projectUnavailable || blockDraftDirty || mappingDraftDirty;
  const referenceNavigationBlocked=busy||blockDraftDirty||mappingDraftDirty;
  const paletteCommands = [
    ...navigation.filter(([, , enabled]) => enabled).map(([, label]) => ({ label: "Открыть: " + label, disabled: label==="Минералы"?referenceNavigationBlocked:blockedNavigation, run: () => goTo(label, true) })),
    { label: "Добавить данные / импорт Excel", disabled: blockedNavigation || !canImport, run: startNewImport },
    { label: "Вставить таблицу из Excel", disabled: blockedNavigation || !canImport, run: startClipboardImport },
    { label: "Построить диаграммы из отбора", disabled: blockedNavigation || !databasePath || !selectedAnalysisIds.length, run: () => openPlots() },
    { label: "Снять отбор", disabled: blockedNavigation || !selectedAnalysisIds.length, run: () => setSelectedAnalysisIds([]) },
    { label: "Обучение: тур по PetroLab", run: startTour },
    { label: "Горячие клавиши / справка", run: () => setShortcutHelp(true) },
  ].filter(command => command.label.toLowerCase().includes(commandQuery.trim().toLowerCase()));
  const runCommand = command => {
    if (!command || command.disabled) return;
    setCommandPalette(false);
    command.run();
  };
  const sidebar = <aside className="sidebar">
        {compact && <button className="outline-button" onClick={() => menu.current.close()}>Закрыть меню</button>}
        <div className="brand">
          <div className="brand-mark"><Database size={30} weight="duotone" /></div>
          <div><strong>PetroLab</strong><span>Desktop v2 alpha</span></div>
        </div>
        <nav>
          {navigation.map(([Icon, label, enabled]) => (
            <button
              className={`${screen === label ? "nav-item active" : "nav-item"}${enabled ? "" : " disabled"}`}
              key={label}
              data-tour-screen={label}
              disabled={!enabled || (label==="Минералы"?referenceNavigationBlocked:blockedNavigation)}
              onClick={() => {menu.current?.close(); goTo(label, enabled);}}
              title={enabled ? label : "Экран ещё не подключён в этой alpha-сборке"}
            >
              <Icon size={19} /><span>{label}</span>{!enabled && <small>скоро</small>}
            </button>
          ))}
        </nav>
        <div className="side-footer"><Info size={18} /><span>Локальный проект</span></div>
      </aside>;

  return (
    <main className="app-shell" data-tour-step={tourStep?.screen === screen ? (tourStep.target ?? tourStep.id) : undefined}>
      {compact ? <dialog className="compact-menu" ref={menu} aria-label="Разделы"
        onClose={() => menuButton.current?.focus()} onKeyDown={e => e.stopPropagation()}>{sidebar}</dialog> : sidebar}
      <section className="workspace">
        <header className="topbar">
          {compact && <button className="outline-button" ref={menuButton} aria-haspopup="dialog"
            onClick={() => menu.current.showModal()}>Разделы</button>}
          <div>
            <h2>{screen}</h2>
            {projectUnavailable ? <p>{projectOpenError ? "Проект не открыт" : "Открываю проект…"}</p> :
              <p>Источников: <b>{project.source_count}</b> · импортов: <b>{project.import_batch_count}</b> · анализов: <b>{project.total}</b></p>}
          </div>
          <div className="top-actions">
            <button type="button" ref={tourTrigger} className="outline-button" aria-expanded={tour !== null}
              onClick={tour === null ? startTour : closeTour}>Обучение</button>
            <button className="outline-button" onClick={startNewImport} disabled={busy || !canImport} title={importHint}><Plus size={18} /> Добавить данные</button>
            <button className="outline-button" type="button" data-tour-target="checkpoint" disabled={blockedNavigation||!databasePath||!desktopRuntimeAvailable} onClick={()=>setCheckpointOpen(true)}>Рабочие состояния</button>
            <button className="icon-button" disabled title="Настройки будут подключены позже"><GearSix size={21} /></button>
          </div>
        </header>

        {tour && <FirstRunTour chapter={tour.chapter} index={tour.index} screen={screen} blocked={blockedNavigation}
          desktopAvailable={desktopRuntimeAvailable} onChange={(index) => setTour(current => current && ({ ...current, index }))}
          onChapter={(chapter) => setTour({ chapter, index: 0 })} onClose={closeTour}
          onNavigate={(target) => goTo(target, true)} onDownload={async (name) => {
            try {
              await saveTourExample(name);
            } catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
          }} />}
        {activity && <div className="global-message activity" role="status" aria-live="polite" aria-atomic="true"><SpinnerGap className="spin" size={20} /><span>{activity}</span></div>}
        {!desktopRuntimeAvailable && <div className="global-message activity"><Info size={20} /><span>Предпросмотр проверяет компоновку. Выбор и импорт файлов доступны в установленном PetroLab Desktop.</span></div>}
        {error && <div className="global-message error"><Warning size={20} weight="fill" /><span>{error}</span></div>}
        {success && <div className="global-message success"><CheckCircle size={20} weight="fill" /><span>{success}</span></div>}

        {screen === "Обзор" && <ProjectOverview load={loadOverview} project={project} workspace={workspace}
          archiveCommand={desktopRuntimeAvailable && databasePath ? async (action, payload) =>
            unwrap(await invokePetrolab("project.archive." + action, { ...payload, project_database_path: databasePath })) : null}
          onSaveTask={async (task) => unwrap(await saveProjectWorkPlanTask(databasePath, task))}
          selectionCount={selectedAnalysisIds.length} busy={busy} canImport={canImport} onImport={startNewImport} onClipboardImport={startClipboardImport} projectOpenError={projectOpenError}
          onOpenProject={openExistingProject} onResume={() => setScreen("Импорт")} onSource={openSearchSource} onGroup={openOverviewGroup} />}
        {screen === "Поиск" && <ProjectSearch seed={searchSeed} queryProject={queryProject} onOpenAnalysis={openSearchAnalysis}
          publicationCommand={databasePath && (async (command, payload) => unwrap(await invokePetrolab(command,
            { ...payload, project_database_path: databasePath })))}
          interpretPhrase={async (phrase) => unwrap(await interpretProjectSearch(phrase))}
          onEditAnalysis={(id) => openSearchAnalysis(id, true)}
          onOpenSample={openSearchSample}
          queryAnalysisIds={async (query) => unwrap(await queryProjectAnalysisIds(databasePath, query))}
          selectionCount={selectedAnalysisIds.length} busy={busy}
          hiddenAnalysisIds={hiddenAnalysisIds} onSetVisibility={setPlotVisibility}
          hiddenSourceIds={hiddenSourceIds} onToggleSource={togglePlotSource}
          onUndoVisibility={visibilityOperation ? undoVisibility : null}
          onCreateWorkGroup={saveWorkGroup} generationActions={generationActions}
          onBeginPointLink={beginSearchPointLink}
          onPlot={openPlots}
          onAddSelection={(ids) => setSelectedAnalysisIds((current) => [...new Set([...current, ...ids])])} />}
        {screen === "Минералы" && <ReferenceLibraryWorkspace api={REFERENCE_API} canCompare={Boolean(databasePath)&&!busy}
          onCompare={selection=>{if(!databasePath||busy)return;viewMemory.plot.referenceConfig={...referencePreferences(selection),enabled:false};
            setPointPlot(null);if(viewMemory.plot.opened)setScreen("Построение");else openPlots();}}/>}
        {screen === "Породы" && <RocksWorkspace key={databasePath || "no-project"} projectDatabasePath={databasePath}
          session={rocksSession} referenceApi={REFERENCE_API} onOpenReferenceLibrary={()=>goTo("Минералы",true)} hiddenAnalysisIds={hiddenAnalysisIds} hiddenSourceIds={hiddenSourceIds} Normalization={RocksNormalization} Isotopes={RocksIsotopes} onOpenSample={openSearchSample}
          onOpenHarker={(ids,axes)=>{
            if (busy || !databasePath || !ids.length) return;
            openPlots(ids);
            Object.assign(viewMemory.plot,{panels:[{id:crypto.randomUUID(),kind:"binary",axes}],layers:[],views:new Map(),
              colorMode:"source",schemeLoaded:false,photoView:null,scrollTop:0,scrollLeft:0});
            setCheckpointEpoch(n=>n+1);
          }} />}
        {["Образцы", "Связи", "Изображения"].includes(screen) && <SampleWorkspace key={screen} viewMemory={viewMemory.samples} loadSamples={loadSamples} loadSample={loadSample}
          loadPointRegistry={screen === "Связи" && databasePath ? loadPointRegistry : undefined}
          onAddPointSelection={ids => setSelectedAnalysisIds(current => [...new Set([...current, ...ids])])}
          onPlotPointAnalyses={openPlots}
          onPlotPoints={openPointPlots}
          initialTab={screen === "Связи" ? "Точки" : screen === "Изображения" ? "Изображения" : "Обзор"}
          initialSampleId={screen === "Образцы" ? navigationSampleId : pointLinkScope?.sampleId}
          pointLinkScope={pointLinkScope} onClearPointLinkScope={() => setPointLinkScope(null)}
          saveContext={async (id, context, revision) => unwrap(await saveSampleContext(databasePath, id, context, revision))}
          addNote={async (id, author, body) => unwrap(await addSampleNote(databasePath, id, author, body))}
          onImportMedia={databasePath && desktopRuntimeAvailable ? () => setScreen("Импорт изображений") : undefined}
          previewMedia={async (id, region) => unwrap(await previewProjectMedia(databasePath, id, region))}
          mediaLinks={{
            createRegion: async (id, geometry) => unwrap(await createMediaRegion(databasePath, id, geometry)),
            list: loadMediaLinks,
            change: async (id, asset, attached) => unwrap(await setMediaLink(databasePath, id, asset, attached)),
            importPhoto: async (id, photo, type) => unwrap(await importLinkedPhoto(databasePath, id, photo, type)),
            pick: desktopRuntimeAvailable ? pickMediaFiles : undefined,
            previewInput: async (path) => unwrap(await previewMediaFile(path)),
          }}
          exportOriginal={async (image) => {
            const destination = await pickMediaExportPath(image.display_name);
            return destination ? unwrap(await exportMediaOriginal(databasePath, image.media_asset_id, destination)) : null;
          }}
          exportRendered={async (image, options) => {
            const base = image.display_name.replace(/\.[^.]+$/, "");
            const destination = await pickMediaExportPath(`${base}-annotated.png`);
            return destination ? unwrap(await exportMediaRendered(databasePath, image.media_asset_id, destination, options)) : null;
          }}
          exportBatch={async (ids, options) => {
            const destination = await pickMediaExportPath("PetroLab-images.zip");
            return destination ? unwrap(await exportMediaBatch(databasePath, ids, destination, options)) : null;
          }}
          addPublication={(image, options) => addPublicationItem(
            () => capturePublicationMedia(databasePath, image.media_asset_id, options),
            options ? `${image.display_name} · с разметкой` : image.display_name,
          )}
          pointLinks={{
            loadPoint: loadPointAnalyses,
            queryProject,
            createManualAnalysis: async (id, entry) => unwrap(await createManualPointAnalysis(databasePath, id, entry)),
            createPoint: async (fields) => unwrap(await createSamplePoint(databasePath, fields)),
            changeLink: async (pointId, analysisId, type, actor) => unwrap(await setPointAnalysisLink(databasePath, pointId, analysisId, type, actor)),
            undoLink: async (operationId, actor) => unwrap(await undoPointAnalysisLink(databasePath, operationId, actor)),
            selectedIds: selectedAnalysisIds,
            addToSelection: (id) => setSelectedAnalysisIds((current) => current.includes(id) ? current : [...current, id]),
            openAnalysis: openSearchAnalysis,
            openPlots: ids=>{
              setSelectedAnalysisIds(current=>[...new Set([...current,...ids])]);
              if(!pointPlot && viewMemory.plot.opened && (!plotInputIds || ids.every(id=>plotInputIds.includes(id))))setScreen("Построение");
              else openPlots(ids);
            },
          }}
          onOpenAnalyses={openSampleAnalyses} busy={busy} />}
        {screen === "Импорт изображений" && <MediaImport actions={{
          pick: pickMediaFiles, samples: loadSamples, sample: loadSample,
          pickFolder: pickMediaFolder, inspectFolder: async (path) => unwrap(await inspectMediaFolder(path)),
          loadDraft: loadMediaDraft, saveDraft: async (plan, prior) => unwrap(await saveMediaImportDraft(databasePath, plan, prior)),
          inspect: async (paths) => unwrap(await inspectMediaFiles(paths)),
          preview: previewMediaSource,
          plan: async (assignments) => unwrap(await draftMediaImport(databasePath, assignments)),
          commit: async (plan, draftFingerprint) => unwrap(await commitMediaImport(databasePath, plan, draftFingerprint)),
        }} onCancel={() => setScreen("Изображения")} onDone={(result) => {
          const photoLinks = result.media_link_ids?.length || 0;
          setSuccess(`Изображений импортировано: ${result.created_media_asset_count}. Привязок: ${result.spatial_annotation_count}.`
            + (photoLinks ? ` Связей фото: ${photoLinks}.` : ""));
          setScreen("Изображения");
        }} />}
        {screen === "Статистика" && <StatisticsWorkspace selectedIds={selectedAnalysisIds}
          loadGroups={loadStatisticsGroups} loadRuns={loadStatisticsRuns}
          loadCatalog={async (ids) => unwrap(await getPlotCatalog(databasePath, ids))}
          reviewInput={async (input, features) => unwrap(await reviewStatistics(databasePath, input, features))}
          runClustering={async (review, parameters) => unwrap(await runClustering(databasePath, review, parameters))}
          reviewComparison={async (groupIds, features) => unwrap(await reviewGroupComparison(databasePath, groupIds, features))}
          runComparison={async (review, independent) => unwrap(await runGroupComparison(databasePath, review, independent))}
          openRun={async (id) => unwrap(await openCalculationRun(databasePath, id))}
          onPublishRun={(run) => {
            setPublicationItems((current) => {
              if (current.length >= 24 || current.some((item) => item.kind === "calculation_run" && item.id === run.id)) return current;
              const label = run.input.kind === "independent_work_groups" ? "Сравнение групп" : "K-means";
              return [...current, { draft_id: crypto.randomUUID(), kind: "calculation_run", id: run.id, label, caption: "" }];
            });
            setScreen("Публикации");
          }}
          saveGroup={async (runId, cluster, name, actor) => unwrap(await saveCalculatedCluster(databasePath, runId, cluster, name, actor))} />}
        {screen === "Публикации" && <PublicationWorkspace load={loadPublication} items={publicationItems} setItems={setPublicationItems}
          name={publicationName} setName={setPublicationName} pickFigure={pickPublicationFigure} previewFigureFile={previewFigureFile}
          settings={publicationSettings} setSettings={setPublicationSettings}
          check={async (name, items, settings) => unwrap(await preparePublication(databasePath, name, items, settings))}
          exportZip={async (name, items, fingerprint, settings) => {
            const destination = await pickPublicationExportPath();
            return destination ? unwrap(await exportPublication(databasePath, name, items, fingerprint, destination, settings)) : null;
          }} />}
        {screen === "Построение" && pointPlot && <PointPlotWorkspace key={pointPlot.key} input={pointPlot} updateDraft={updatePointPlot}
          loadPoint={loadPointAnalyses} loadCatalog={loadPointPlotCatalog} loadProjection={loadPointProjection}
          saveLayout={async layout => unwrap(await savePlotSpecification(databasePath, layout))}
          openLayout={restorePlotLayout} loadLayouts={loadPlotLayouts} onExport={savePlotFigure} onAddPublication={addPlotPublication}
          hiddenAnalysisIds={hiddenAnalysisIds} hiddenSourceIds={hiddenSourceIds}
          selectedIds={selectedAnalysisIds} setSelectedIds={setSelectedAnalysisIds} onBack={() => setScreen("Связи")} />}
        {screen === "Построение" && !pointPlot && <PlotWorkspace referenceApi={REFERENCE_API} onOpenReferenceLibrary={()=>goTo("Минералы",true)} loadPhotos={loadPhotoPlotLinks} previewPhoto={previewPhotoPlot} loadProfile={loadZoningProfile} exportProfile={saveZoningFigure} key={checkpointEpoch} viewMemory={viewMemory.plot} loadCatalog={loadPlotCatalog} loadData={loadPlotData} inputIds={plotInputIds}
          loadSelection={loadPlotSelection} loadAnalysis={loadPlotAnalysis} loadColorScheme={loadColorScheme} saveColorScheme={saveColorScheme} loadPresets={loadPresets} savePresets={savePresets} onSummary={openSummary}
          loadLayouts={loadPlotLayouts} saveLayout={async (layout) => unwrap(await savePlotSpecification(databasePath, layout))}
          openLayout={restorePlotLayout} reviewLayout={async id=>unwrap(await reviewPlotReferenceSpecification(databasePath,id))} onExport={savePlotFigure}
          onAddPublication={addPlotPublication}
          selectedIds={selectedAnalysisIds} setSelectedIds={setSelectedAnalysisIds} onBack={() => setScreen("Анализы")}
          hiddenAnalysisIds={hiddenAnalysisIds} hiddenSourceIds={hiddenSourceIds} busy={busy}
          onSetVisibility={setPlotVisibility}
          onUndoVisibility={visibilityOperation ? undoVisibility : null}
          onToggleSource={togglePlotSource} onIsolateSource={isolatePlotSource}
          onOpenAnalysis={id => openSearchAnalysis(id)} onOpenPhotos={openPhotos} />}
        {screen === "Импорт" && (
          <section className={`live-page${sourcePath ? " import-live-page" : ""}`}>
            {!sourcePath && (
              <div className="file-start-card">
                <div className="file-start-icon"><FileArrowUp size={46} weight="duotone" /></div>
                <h1>Добавить файл</h1>
                <p>Если это PetroLab Clean Table, импорт будет коротким. Сырые и неоднозначные Excel откроются в отдельной подготовке.</p>
                <button className="primary-button large" data-tour-target="file" onClick={chooseFile} disabled={busy || !canImport} title={importHint}>
                  {busy ? <SpinnerGap className="spin" size={20} /> : <FileArrowUp size={20} />}
                  {busy ? "Открываю файл…" : "Выбрать файл"}
                </button>
                <button className="outline-button large" onClick={startClipboardImport}
                  disabled={busy || !canImport} title={importHint}>Вставить таблицу из Excel</button>
                <small>Исходный файл не изменяется. Перед чтением PetroLab создаёт локальную временную копию.</small>
              </div>
            )}

            {sourcePath && inspection && recipe && plan && (
              <ImportWorkspace
                key={workspace?.active_source_id}
                workspace={workspace}
                onRecipeReview={workspace && (async (revision) => unwrap(await invokePetrolab(
                  revision ? "import.workspace.preview_recipe" : "import.workspace.list_recipes",
                  { workspace_id: workspace.workspace_id, expected_revision: workspace.draft_revision,
                    source_id: workspace.active_source_id, recipe_revision_id: revision })))}
                onRecipeApply={(report) => decide({ kind: "reuse_recipe", recipe_revision_id: report.recipe_revision_id,
                  confirmation_fingerprint: report.confirmation_fingerprint })}
                focusedIssueKey={focusedIssueKey}
                semanticTools={{ ...semanticTools, onAssignSample: (decision) => decide({ ...decision, kind: "sample_assignment" }),
                  sampleGroupRevision: workspace.draft_revision,
                  onPreviewSampleGroups: async (selection) => unwrap(await previewSampleGroups(workspace, selection)),
                  onApplySampleGroups: (selection) => decide({ ...selection, kind: "sample_groups" }) }}
                onSemanticDecision={(decision) => decide({ ...decision, kind: 'semantic' })}
                onAnalysisDomainDecision={(decision) => decide({ ...decision, kind: 'analysis_domain' })}
                onVerifyMinerals={() => decide({ kind: 'verify_minerals' })}
                onAcceptMineral={(decision) => decide({ ...decision, kind: 'accept_mineral' })}
                onListFormulaMethods={async () => unwrap(await listFormulaMethods())}
                onPreviewFormula={async (previewId, methodId) =>
                  unwrap(await previewImportFormula(workspace, previewId, methodId), { includeDetails: false })}
                onAcceptFormula={(decision) => decide({ ...decision, kind: decision.preview_ids ? 'accept_formula_batch' : 'accept_formula' })}
                onClearFormula={(previewId) => decide({ kind: 'clear_formula', preview_id: previewId })}
                onSelectSource={selectWorkspaceSource}
                onToggleSource={toggleWorkspaceSource}
                sourceName={fileName(sourceDisplayPath || sourcePath)}
                sourceDisplayPath={sourceDisplayPath}
                inspection={inspection}
                recipe={recipe}
                recipeWarnings={visibleRecipeWarnings}
                bulkUnitScopes={bulkUnitScopes}
                bulkIgnoreScopes={bulkIgnoreScopes}
                plan={plan}
                blockPreviews={blockPreviews}
                cleanClassification={cleanClassification}
                detailedReview={detailedReview}
                blockDraftDirty={blockDraftDirty}
                mappingDraftDirty={mappingDraftDirty}
                duplicateReviewRequired={duplicateReviewRequired}
                canSaveImport={canSaveImport}
                plannedMeasurementCount={plannedMeasurementCount}
                unresolvedReviewCount={unresolvedReviewCount}
                busy={busy}
                onOpenDetailed={openDetailedReview}
                onApplySections={applySections}
                onApplyMappings={applyMappings}
                onApplyBulkUnit={applyBulkUnit}
                onApplyBulkIgnore={applyBulkIgnore}
                onBlockDirtyChange={setBlockDraftDirty}
                onMappingDirtyChange={setMappingDraftDirty}
                onKeepAllDuplicates={keepAllDuplicateCandidates}
                onKeepAllWorkspaceDuplicates={() => decide({
                  kind: "workspace_duplicates", fingerprint: workspace.duplicate_comparison.fingerprint,
                })}
                onCommit={commitImport}
                onCancel={cancelImport}
                onChooseOther={chooseFile}
                onChooseClipboard={startClipboardImport}
                onReviewClipboard={(confirmation_fingerprint) => decide({ kind: "clipboard_measurement_review", confirmed: true, confirmation_fingerprint })}
              />
            )}
          </section>
        )}

        {screen === "Анализы" && (
          <AnalysesWorkspace key={checkpointEpoch}
            formulaCommand={async (command, payload) => unwrap(await invokePetrolab(command,
              { ...payload, project_database_path: databasePath }))}
            viewMemory={viewMemory.table}
            project={navigationAnalysis && !project.analyses.some((item) => item.analysis_id === navigationAnalysis.analysis_id)
              ? { ...project, analyses: [...project.analyses, navigationAnalysis] } : project}
            initialFocusedId={navigationAnalysis?.analysis_id}
            initialDraftId={navigationDraftId}
            selectedIds={selectedAnalysisIds}
            setSelectedIds={setSelectedAnalysisIds}
            onListWorkGroups={async () => unwrap(await listWorkGroups(databasePath))}
            onCreateWorkGroup={saveWorkGroup}
            generationActions={generationActions}
            onExportSelection={exportSelection}
            onPublishSelection={publishSelection}
            onSummary={openSummary}
            onOpenPhotos={openPhotos}
            onOpenPlots={(ids, preview) => openPlots(Array.isArray(ids) ? ids : selectedAnalysisIds, preview)}
            plotPreview={{ viewMemory: plotPreviewMemory, loadCatalog: loadPreviewPlotCatalog, loadData: loadScopedPlotData,
              loadColorScheme, loadPresets, loadAnalysis: loadPlotAnalysis }}
            hiddenPlotAnalysisIds={hiddenAnalysisIds}
            onSetPlotVisibility={setPlotVisibility}
            onUndoPlotVisibility={visibilityOperation ? undoVisibility : null}
            onListTableViews={async () => unwrap(await listTableViews(databasePath))}
            onSaveTableView={async (view) => unwrap(await saveTableView(databasePath, view))}
            editDraftActions={{
              list: async (id) => unwrap(await listEditDrafts(databasePath, id)),
              save: async (id, value) => unwrap(await saveEditDraft(databasePath, id, value)),
              check: async (id) => unwrap(await checkEditDraft(databasePath, id)),
              commit: async (id, actor, reason) => unwrap(await commitEditDraft(databasePath, id, actor, reason)),
            }}
            busy={busy}
            onRefresh={() => refreshAnalyses().catch((caught) => setError(caught.message))}
            onRetract={retractLatest}
            onAddData={startNewImport}
            onLoadMore={loadMoreAnalyses}
          />
        )}
      </section>
      {clipboardPasteOpen && <ClipboardPasteDialog pending={busy} submit={chooseClipboard} close={() => setClipboardPasteOpen(false)} />}
      {checkpointOpen && <WorkspaceCheckpoints load={loadCheckpoints} selection={selectedAnalysisIds}
        save={async(name,state)=>unwrap(await saveWorkspaceSnapshot(databasePath,name,state))} restore={restoreCheckpoint} close={()=>setCheckpointOpen(false)}/>}
      {photoAnalysisId&&<AnalysisPhotos key={photoAnalysisId} id={photoAnalysisId}
        load={id=>listAnalysisPhotos(databasePath,id).then(unwrap)} preview={(id,region)=>previewProjectMedia(databasePath,id,region).then(unwrap)}
        close={()=>setPhotoAnalysisId("")}/>}
      {summaryRequest && <SelectionSummary ids={summaryRequest} load={ids=>getSelectionSummary(databasePath,ids).then(unwrap)} close={()=>setSummaryRequest(null)} />}
      {commandPalette && <div className="import-result-overlay" role="presentation" onMouseDown={event => {
        if (event.target === event.currentTarget) setCommandPalette(false);
      }}>
        <section className="import-result-dialog" role="dialog" aria-modal="true" aria-label="Быстрые команды PetroLab">
          <header><div><h2>Быстрые команды</h2><p>Найти действие · Ctrl+K</p></div>
            <button type="button" onClick={() => setCommandPalette(false)} aria-label="Закрыть команды">×</button></header>
          <div className="import-result-tools"><input autoFocus aria-label="Найти команду" value={commandQuery}
            onChange={event => setCommandQuery(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter") { event.preventDefault(); runCommand(paletteCommands.find(command => !command.disabled)); } }} /></div>
          <div className="command-palette-results">
            {paletteCommands.map(command => <button type="button" className="outline-button" key={command.label} disabled={command.disabled}
              onClick={() => runCommand(command)}>{command.label}</button>)}
            {!paletteCommands.length && <p>Команды не найдены.</p>}
          </div>
        </section>
      </div>}
      {shortcutHelp && <div className="import-result-overlay" role="presentation" onMouseDown={event => {
        if (event.target === event.currentTarget) setShortcutHelp(false);
      }}>
        <section className="import-result-dialog" role="dialog" aria-modal="true" aria-label="Горячие клавиши PetroLab">
          <header><div><h2>Горячие клавиши PetroLab</h2><p>Отбор и навигация не изменяют исходные данные.</p></div>
            <button type="button" autoFocus onClick={() => setShortcutHelp(false)} aria-label="Закрыть памятку">×</button></header>
          <div className="import-result-tools"><b>Таблица</b></div>
          <div className="import-result-table-wrap"><table className="import-result-table"><tbody>
            <tr><td>Ctrl+F</td><td>Поиск анализов</td></tr>
            <tr><td>Ctrl+A / Ctrl+C</td><td>Выбрать показанные / копировать выбранные показанные строки</td></tr>
            <tr><td>Стрелки / Shift+стрелки</td><td>Фокус / отбор диапазона</td></tr>
            <tr><td>F2</td><td>Открыть черновик правки текущего анализа</td></tr>
            <tr><td>Esc</td><td>Очистить поиск или снять отбор</td></tr>
          </tbody></table></div>
          <div className="import-result-tools"><b>Диаграммы</b></div>
          <div className="import-result-table-wrap"><table className="import-result-table"><tbody>
            <tr><td>Клик по пустому полю</td><td>Снять отбор</td></tr>
            <tr><td>Shift / Ctrl / Alt + отбор</td><td>Добавить / переключить / исключить</td></tr>
            <tr><td>Двойной клик по точке</td><td>Открыть анализ</td></tr>
            <tr><td>Ctrl+клик по источнику</td><td>Изолировать источник; повторить — показать все</td></tr>
            <tr><td>Ctrl+колесо / пробел+мышь / Home</td><td>Масштаб / панорама / автомасштаб</td></tr>
            <tr><td>Ctrl+Z / Ctrl+Shift+Z</td><td>Отменить / вернуть отбор (таблица и графики)</td></tr>
            <tr><td>F1 / Esc</td><td>Открыть / закрыть памятку</td></tr>
            <tr><td>Ctrl+K</td><td>Быстрые команды</td></tr>
            <tr><td>Правый клик</td><td>Действия с анализом или точкой</td></tr>
          </tbody></table></div>
        </section>
      </div>}
    </main>
  );
}
