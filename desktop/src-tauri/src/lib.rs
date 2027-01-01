use std::{
    env,
    fs,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
};

use serde_json::{json, Value};
use tauri::{path::BaseDirectory, AppHandle, Manager, State};
use uuid::Uuid;

struct PythonService {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

impl PythonService {
    fn start(app: &AppHandle) -> Result<Self, String> {
        let use_development_python = cfg!(debug_assertions) || env::var("PETROLAB_PYTHON").is_ok();
        let mut command = if use_development_python {
            let executable = env::var("PETROLAB_PYTHON").unwrap_or_else(|_| "python".to_owned());
            let mut command = Command::new(executable);
            command.args(["-m", "petrolab.ndjson_service"]);
            if let Ok(python_path) = env::var("PETROLAB_PYTHONPATH") {
                command.env("PYTHONPATH", python_path);
            }
            command
        } else {
            let service = app
                .path()
                .resolve("binaries/petrolab-service.exe", BaseDirectory::Resource)
                .map_err(|error| format!("Cannot resolve bundled scientific service: {error}"))?;
            Command::new(service)
        };
        command
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());

        let mut child = command.spawn().map_err(|error| format!("Cannot start PetroLab scientific service: {error}"))?;
        let stdin = child.stdin.take().ok_or("Scientific service stdin is unavailable.")?;
        let stdout = child.stdout.take().ok_or("Scientific service stdout is unavailable.")?;
        Ok(Self { child, stdin, stdout: BufReader::new(stdout) })
    }

    fn request(&mut self, envelope: Value) -> Result<Value, String> {
        let request_id = envelope
            .get("request_id")
            .and_then(Value::as_str)
            .ok_or("Desktop request has no request_id.")?
            .to_owned();
        serde_json::to_writer(&mut self.stdin, &envelope).map_err(|error| format!("Cannot encode request: {error}"))?;
        self.stdin.write_all(b"\n").map_err(|error| format!("Cannot send request: {error}"))?;
        self.stdin.flush().map_err(|error| format!("Cannot flush request: {error}"))?;

        // Read the whole NDJSON record as bytes first. If one response is ever
        // malformed, the complete line is still consumed and the next request
        // can use the same long-lived service instead of inheriting a poisoned
        // partial UTF-8 buffer.
        let mut line = Vec::new();
        let read = self
            .stdout
            .read_until(b'\n', &mut line)
            .map_err(|error| format!("Cannot read scientific service response: {error}"))?;
        if read == 0 {
            return Err("Scientific service stopped before responding.".to_owned());
        }
        let response: Value = serde_json::from_slice(&line)
            .map_err(|error| format!("Scientific service returned invalid UTF-8/JSON: {error}"))?;
        if response.get("request_id").and_then(Value::as_str) != Some(request_id.as_str()) {
            return Err("Scientific service response does not match the request.".to_owned());
        }
        Ok(response)
    }

    fn shutdown(&mut self) {
        let shutdown = json!({
            "protocol_version": "1.0",
            "request_id": Uuid::new_v4().to_string(),
            "command": "shutdown",
            "payload": {},
        });
        let _ = serde_json::to_writer(&mut self.stdin, &shutdown);
        let _ = self.stdin.write_all(b"\n");
        let _ = self.stdin.flush();
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            if self.child.try_wait().ok().flatten().is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(25));
        }
    }
}

impl Drop for PythonService {
    fn drop(&mut self) {
        self.shutdown();
        let _ = self.child.kill();
    }
}

#[tauri::command]
async fn petrolab_command(
    envelope: Value,
    service: State<'_, Arc<Mutex<PythonService>>>,
) -> Result<Value, String> {
    let service = Arc::clone(service.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let mut service = service
            .lock()
            .map_err(|_| "Scientific service lock is unavailable.".to_owned())?;
        service.request(envelope)
    })
    .await
    .map_err(|error| format!("Scientific service task failed: {error}"))?
}

fn staging_root(app: &AppHandle) -> Result<PathBuf, String> {
    let root = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("Cannot resolve PetroLab application data directory: {error}"))?
        .join("import-staging");
    fs::create_dir_all(&root).map_err(|error| format!("Cannot create PetroLab import staging directory: {error}"))?;
    Ok(root)
}

#[tauri::command]
fn pick_import_file() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("PetroLab data", &["xls", "xlsx", "csv", "tsv"])
        .pick_file()
        .map(|source| source.to_string_lossy().into_owned())
}

#[tauri::command]
async fn pick_archive_path(save: bool) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        if save {
            pick_named_export_path("Project.petrolab", "PetroLab")
        } else {
            rfd::FileDialog::new()
                .add_filter("PetroLab", &["petrolab"])
                .pick_file()
                .map(|path| path.to_string_lossy().into_owned())
        }
    })
    .await
    .map_err(|error| format!("Не удалось открыть диалог выбора архива: {error}"))
}

#[tauri::command]
async fn pick_existing_project() -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(|| {
        rfd::FileDialog::new()
            .set_title("Открыть существующий проект PetroLab")
            .add_filter("Проект PetroLab", &["sqlite"])
            .pick_file()
            .map(|path| path.to_string_lossy().into_owned())
    })
    .await
    .map_err(|error| format!("Не удалось открыть диалог выбора проекта. {error}"))
}

#[tauri::command]
fn open_project_window(app: AppHandle, path: String) -> Result<(), String> {
    let path = PathBuf::from(path);
    if !path.is_absolute() || !path.is_file() {
        return Err("Выбранный файл проекта недоступен.".to_owned());
    }
    let selected = fs::canonicalize(&path)
        .map_err(|error| format!("Не удалось прочитать путь проекта. {error}"))?;
    if fs::canonicalize(project_database_path(app)?).is_ok_and(|current| current == selected) {
        return Err("Этот проект уже открыт в текущем окне.".to_owned());
    }
    let executable = env::current_exe()
        .map_err(|error| format!("Не удалось найти PetroLab. {error}"))?;
    Command::new(executable)
        .env("PETROLAB_PROJECT_DATABASE", path)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| format!("Не удалось открыть окно проекта. {error}"))?;
    Ok(())
}

#[tauri::command]
fn pick_analysis_export_path(format: Option<String>) -> Option<String> {
    if format.as_deref() == Some("csv") {
        pick_named_export_path("PetroLab-selection.csv", "CSV")
    } else {
        pick_named_export_path("PetroLab-selection.xlsx", "Excel workbook")
    }
}

#[tauri::command]
fn pick_media_files() -> Vec<String> {
    rfd::FileDialog::new()
        .add_filter("Images", &["png", "jpg", "jpeg", "tif", "tiff", "bmp"])
        .pick_files()
        .unwrap_or_default()
        .into_iter()
        .map(|path| path.to_string_lossy().into_owned())
        .collect()
}

#[tauri::command]
async fn pick_media_folder() -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(|| {
        rfd::FileDialog::new()
            .pick_folder()
            .map(|path| path.to_string_lossy().into_owned())
    })
    .await
    .map_err(|error| format!("Cannot select an image folder: {error}"))
}

#[tauri::command]
async fn pick_reference_bundle(folder: bool) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let dialog = rfd::FileDialog::new().set_title("Подключить справочную библиотеку PetroLab");
        let selected = if folder { dialog.pick_folder() } else { dialog.add_filter("ZIP справочников", &["zip"]).pick_file() };
        selected.map(|path| path.to_string_lossy().into_owned())
    }).await.map_err(|error| format!("Не удалось выбрать справочную библиотеку: {error}"))
}

#[tauri::command]
fn pick_publication_figure(format: Option<String>) -> Option<String> {
    let (label, extensions): (&str, &[&str]) = match format.as_deref() {
        Some("pdf") => ("PDF", &["pdf"]),
        Some("tiff") => ("TIFF", &["tif", "tiff"]),
        Some("png") => ("PNG", &["png"]),
        _ => ("SVG", &["svg"]),
    };
    rfd::FileDialog::new()
        .add_filter(label, extensions)
        .pick_file()
        .map(|path| path.to_string_lossy().into_owned())
}

#[tauri::command]
fn pick_publication_export_path() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("ZIP", &["zip"])
        .set_file_name("PetroLab-publication.zip")
        .save_file()
        .map(|mut path| {
            if path.extension().is_none() {
                path.set_extension("zip");
            }
            path.to_string_lossy().into_owned()
        })
}

#[tauri::command]
fn pick_media_export_path(name: String) -> Option<String> {
    let label = if name.ends_with(".zip") { "ZIP" } else { "Image" };
    pick_named_export_path(&name, label)
}

fn pick_named_export_path(name: &str, label: &str) -> Option<String> {
    let name = std::path::Path::new(name).file_name()?.to_str()?;
    let extension = std::path::Path::new(name).extension()?.to_str()?;
    rfd::FileDialog::new()
        .add_filter(label, &[extension])
        .set_file_name(name)
        .save_file()
        .map(|mut path| {
            if path.extension().is_none() {
                path.set_extension(extension);
            }
            path.to_string_lossy().into_owned()
        })
}

// The renderer supplies only one known basename, never bytes or a source/destination path.
#[tauri::command]
async fn save_tour_example(name: String) -> Result<(), String> {
    let bytes: &'static [u8] = match name.as_str() {
        "ui-clean-table.csv" => include_bytes!("../../../fixtures/import/ui-clean-table.csv"),
        "m1_1_ambiguous_multisheet.xlsx" => include_bytes!("../../../fixtures/import/m1_1_ambiguous_multisheet.xlsx"),
        "ui-olivine-practice.csv" => include_bytes!("../../../fixtures/import/ui-olivine-practice.csv"),
        "ui-afm-practice.csv" => include_bytes!("../../../fixtures/import/ui-afm-practice.csv"),
        "val-d-ala-trace-averages.csv" => include_bytes!("../../../fixtures/import/mineral-recognition/val-d-ala-trace-averages.csv"),
        _ => return Err("Неизвестный учебный файл.".to_owned()),
    };
    tauri::async_runtime::spawn_blocking(move || {
        if let Some(path) = pick_named_export_path(&name, "PetroLab") {
            let mut file = fs::OpenOptions::new().write(true).create_new(true).open(path)
                .map_err(|error| {
                    if error.kind() == std::io::ErrorKind::AlreadyExists {
                        "Файл уже существует. Выберите новое имя для учебной копии.".to_owned()
                    } else { format!("Не удалось создать учебный файл: {error}") }
                })?;
            file.write_all(bytes).map_err(|error| format!("Не удалось сохранить учебный файл: {error}"))?;
        }
        Ok(())
    }).await.map_err(|error| format!("Не удалось открыть диалог сохранения: {error}"))?
}

#[tauri::command]
async fn pick_plot_export_path(name: String) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || pick_named_export_path(&name, "PetroLab"))
        .await
        .map_err(|error| format!("Не удалось открыть диалог сохранения графика. {error}"))
}

fn stage_import_copy(root: PathBuf, source: PathBuf) -> Result<Value, String> {
    if !source.is_file() {
        return Err(format!("Selected source is no longer available: {}", source.to_string_lossy()));
    }
    let file_name = source
        .file_name()
        .ok_or("Selected import file has no file name.")?
        .to_owned();
    let staging_directory = root.join(Uuid::new_v4().to_string());
    fs::create_dir_all(&staging_directory)
        .map_err(|error| format!("Cannot create temporary import directory: {error}"))?;
    let staged = staging_directory.join(file_name);

    if let Err(error) = fs::copy(&source, &staged) {
        let _ = fs::remove_dir_all(&staging_directory);
        return Err(format!(
            "PetroLab can see the selected path but Windows did not allow the file to be read: {} ({error}). If this is a mapped network drive such as O:, reopen PetroLab normally rather than from an elevated installer, or use the network/UNC location.",
            source.to_string_lossy()
        ));
    }

    Ok(json!({
        "original_path": source.to_string_lossy(),
        "local_path": staged.to_string_lossy(),
    }))
}

#[tauri::command]
async fn stage_import_file(app: AppHandle, source_path: String) -> Result<Value, String> {
    let root = staging_root(&app)?;
    tauri::async_runtime::spawn_blocking(move || stage_import_copy(root, PathBuf::from(source_path)))
        .await
        .map_err(|error| format!("Import staging task failed: {error}"))?
}

fn stage_clipboard_text(root: PathBuf, text: String) -> Result<Value, String> {
    const MAX_BYTES: usize = 8 * 1024 * 1024;
    if text.trim().is_empty() || text.len() > MAX_BYTES || text.contains('\0') {
        return Err("Нужен непустой диапазон Excel размером до 8 МБ.".to_owned());
    }
    let id = Uuid::new_v4().to_string();
    let directory = root.join(&id);
    fs::create_dir_all(&root).map_err(|error| format!("Cannot create import staging: {error}"))?;
    fs::create_dir(&directory).map_err(|error| format!("Cannot create clipboard staging: {error}"))?;
    let name = format!("Скопированные значения Excel {}.cliptsv", &id[..8]);
    let staged = directory.join(&name);
    let result = (|| -> Result<(), std::io::Error> {
        let mut file = fs::OpenOptions::new().write(true).create_new(true).open(&staged)?;
        file.write_all(text.as_bytes())?;
        file.sync_all()
    })();
    if let Err(error) = result {
        let _ = fs::remove_dir_all(&directory);
        return Err(format!("Не удалось сохранить копию диапазона: {error}"));
    }
    Ok(json!({
        "original_path": name,
        "local_path": staged.to_string_lossy(),
    }))
}

#[tauri::command]
async fn stage_clipboard_import(app: AppHandle, text: String) -> Result<Value, String> {
    let root = staging_root(&app)?;
    tauri::async_runtime::spawn_blocking(move || stage_clipboard_text(root, text))
        .await
        .map_err(|error| format!("Clipboard staging task failed: {error}"))?
}

#[tauri::command]
async fn clear_import_staging(app: AppHandle, staged_path: String) -> Result<(), String> {
    let root = staging_root(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let candidate = PathBuf::from(staged_path);
        if !candidate.starts_with(&root) {
            return Err("Refusing to remove a file outside PetroLab import staging.".to_owned());
        }
        if let Some(directory) = candidate.parent() {
            if directory.exists() {
                fs::remove_dir_all(directory).map_err(|error| format!("Cannot clear temporary import file: {error}"))?;
            }
        }
        Ok(())
    })
    .await
    .map_err(|error| format!("Import cleanup task failed: {error}"))?
}

#[tauri::command]
fn project_database_path(app: AppHandle) -> Result<String, String> {
    if let Some(value) = env::var_os("PETROLAB_PROJECT_DATABASE") {
        let path = PathBuf::from(value);
        if !path.is_absolute() || !path.is_file() {
            return Err("Указанный файл проекта PetroLab недоступен. Проверьте абсолютный путь.".to_owned());
        }
        return path
            .to_str()
            .map(str::to_owned)
            .ok_or_else(|| "Путь к проекту содержит неподдерживаемые символы.".to_owned());
    }
    let directory = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("Cannot resolve PetroLab application data directory: {error}"))?;
    fs::create_dir_all(&directory).map_err(|error| format!("Cannot create PetroLab application data directory: {error}"))?;
    Ok(directory.join("petrolab-v2.sqlite").to_string_lossy().into_owned())
}

#[tauri::command]
fn open_external_url(url: &str) -> Result<(), String> {
    let url = tauri::Url::parse(url).map_err(|_| "Некорректная внешняя ссылка.".to_owned())?;
    if !matches!(url.scheme(), "https" | "http")
        || !url.has_host()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("Разрешены только ссылки HTTP и HTTPS без учётных данных.".to_owned());
    }
    open_in_system_browser(&url)
}

#[cfg(windows)]
fn open_in_system_browser(url: &tauri::Url) -> Result<(), String> {
    use std::{iter, ptr};
    use windows_sys::{core::w, Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL}};

    let address: Vec<u16> = url.as_str().encode_utf16().chain(iter::once(0)).collect();
    // ShellExecuteW reads this null-terminated buffer during the call.
    let result = unsafe {
        ShellExecuteW(
            ptr::null_mut(), w!("open"), address.as_ptr(), ptr::null(), ptr::null(), SW_SHOWNORMAL,
        )
    };
    if result as isize > 32 {
        Ok(())
    } else {
        Err("Не удалось открыть ссылку в системном браузере.".to_owned())
    }
}

#[cfg(not(windows))]
fn open_in_system_browser(_url: &tauri::Url) -> Result<(), String> {
    Err("Открытие внешних ссылок доступно в Windows.".to_owned())
}

pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let service = PythonService::start(app.handle()).map_err(std::io::Error::other)?;
            app.manage(Arc::new(Mutex::new(service)));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            petrolab_command,
            pick_import_file,
            save_tour_example,
            pick_existing_project,
            pick_archive_path,
            open_project_window,
            pick_analysis_export_path,
            pick_media_files,
            pick_media_folder,
            pick_reference_bundle,
            pick_media_export_path,
            pick_publication_figure,
            pick_publication_export_path,
            pick_plot_export_path,
            stage_import_file,
            stage_clipboard_import,
            clear_import_staging,
            open_external_url,
            project_database_path
        ])
        .run(tauri::generate_context!())
        .expect("Tauri application failed");
}
