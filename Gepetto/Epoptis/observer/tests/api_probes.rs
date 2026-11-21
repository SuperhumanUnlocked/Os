//! Compile-only API probes for the frozen Observer dependency graph (BL-183 AP-3).
//!
//! Each probe is a plain function that names the real types, functions and
//! feature-gated items BL-192 will need, so a missing feature or a changed API in
//! the locked versions fails `cargo test --no-run`. Nothing here is called: no
//! listener, watcher, process, timer, job object or file is ever created.
//! Compile-only until BL-192, which replaces these probes with real behaviour
//! and real tests.

use std::error::Error;
use std::io::{self, Write as _};
use std::os::windows::ffi::OsStrExt as _;
use std::path::{Path, PathBuf};
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::time::Duration;

use arc_swap::ArcSwap;
use axum::http::{HeaderValue, Method};
use axum::routing::get;
use axum::{Json, Router};
use notify::event::ModifyKind;
use notify::{Event, EventKind, RecursiveMode, Watcher as _};
use serde::{Deserialize, Serialize};
use sysinfo::{Pid, ProcessRefreshKind, ProcessesToUpdate, System, UpdateKind};
use tempfile::NamedTempFile;
use tokio::io::{AsyncReadExt as _, AsyncWriteExt as _};
use tokio::sync::mpsc::UnboundedSender;
use tokio_util::sync::CancellationToken;
use tower::ServiceBuilder;
use tower_http::cors::{AllowOrigin, CorsLayer};
use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
use windows_sys::Win32::Storage::FileSystem::{
    MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH, MoveFileExW,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_BASIC_LIMIT_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JobObjectExtendedLimitInformation, SetInformationJobObject,
};
use windows_sys::Win32::System::Threading::{OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE};

/// Published Observer state as the probes see it: serde both ways (P1 JSON, P5 file).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
struct Snapshot {
    generation: u64,
    subjects: Vec<String>,
}

async fn snapshot_get() -> Json<Snapshot> {
    Json(Snapshot {
        generation: 0,
        subjects: Vec::new(),
    })
}

async fn snapshot_post(Json(snapshot): Json<Snapshot>) -> Json<Snapshot> {
    Json(snapshot)
}

/// P1 guards the BL-192 local HTTP surface: an axum `Router` with JSON handlers,
/// served by `axum::serve` on a tokio `TcpListener` (features `tokio` + `http1`,
/// tokio `net`), with a tower-http `CorsLayer` (feature `cors`) applied through a
/// tower `ServiceBuilder` as a `Layer`.
#[allow(dead_code)]
async fn p1_http_router_cors(listener: tokio::net::TcpListener) -> io::Result<()> {
    let cors = CorsLayer::new()
        .allow_origin(AllowOrigin::exact(HeaderValue::from_static(
            "https://localhost",
        )))
        .allow_methods([Method::GET, Method::POST]);
    let app: Router = Router::new()
        .route("/snapshot", get(snapshot_get).post(snapshot_post))
        .layer(ServiceBuilder::new().layer(cors));
    axum::serve(listener, app).await
}

/// P2 guards BL-192 child-process supervision: a multi-thread tokio runtime
/// (`rt-multi-thread`, `time`, `io`) drives a `tokio::process` child (`process`)
/// that is waited for, cancelled through a `tokio_util` `CancellationToken`, or
/// stopped after a `tokio::time` deadline, all raced in `select!` (`macros`).
#[allow(dead_code)]
fn p2_process_cancellation(cancel: &CancellationToken) -> io::Result<Option<ExitStatus>> {
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?;
    let token = cancel.child_token();
    runtime.block_on(async move {
        let mut command = tokio::process::Command::new("cmd.exe");
        command
            .args(["/C", "exit", "0"])
            .stdin(Stdio::null())
            .kill_on_drop(true);
        let mut child: tokio::process::Child = command.spawn()?;
        let finished = tokio::select! {
            status = child.wait() => Some(status?),
            () = token.cancelled() => None,
            () = tokio::time::sleep(Duration::from_secs(30)) => None,
        };
        if finished.is_none() {
            child.start_kill()?;
            child.kill().await?;
        }
        Ok(finished)
    })
}

/// P3 guards BL-192 process ownership on Windows: open a process handle and close
/// it, create a Job Object, set the kill-on-close extended limit and assign
/// processes to it (`Win32_Foundation`, `Win32_System_Threading`,
/// `Win32_System_JobObjects`, and `Win32_Security`, which gates
/// `CreateJobObjectW`). The tokio child's raw handle is the same `HANDLE` type.
#[allow(dead_code)]
fn p3_job_object(pid: u32, child: &tokio::process::Child) -> io::Result<()> {
    let limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION {
        BasicLimitInformation: JOBOBJECT_BASIC_LIMIT_INFORMATION {
            LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            ..Default::default()
        },
        ..Default::default()
    };
    let size = u32::try_from(size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>())
        .map_err(io::Error::other)?;
    // SAFETY: null security attributes and a null name create an unnamed job
    // with the default descriptor; every handle is checked before use and closed
    // exactly once; `limits` outlives the call that reads it.
    unsafe {
        let job: HANDLE = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        let configured = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            (&raw const limits).cast(),
            size,
        );
        let process: HANDLE = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid);
        let assigned = !process.is_null() && AssignProcessToJobObject(job, process) != 0;
        let child_assigned = child
            .raw_handle()
            .is_some_and(|handle| AssignProcessToJobObject(job, handle) != 0);
        if !process.is_null() {
            CloseHandle(process);
        }
        CloseHandle(job);
        if configured == 0 || !assigned || !child_assigned {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

/// P4 guards BL-192 file observation: the notify recommended watcher, which on
/// Windows is the `ReadDirectoryChangesWatcher` backend (no feature needed),
/// watching recursively and mapping `Event`/`EventKind` (including renames, the
/// shape of an atomic replace) onto a tokio channel (`sync`).
#[allow(dead_code)]
fn p4_watcher(
    root: &Path,
    changed: UnboundedSender<PathBuf>,
) -> notify::Result<notify::ReadDirectoryChangesWatcher> {
    let handler = move |result: notify::Result<Event>| match result {
        Ok(event) => forward_changes(event, &changed),
        Err(error) => tracing::warn!(%error, "watch error"),
    };
    let mut watcher: notify::RecommendedWatcher = notify::recommended_watcher(handler)?;
    watcher.watch(root, RecursiveMode::Recursive)?;
    Ok(watcher)
}

fn forward_changes(event: Event, changed: &UnboundedSender<PathBuf>) {
    match event.kind {
        EventKind::Create(_)
        | EventKind::Remove(_)
        | EventKind::Modify(ModifyKind::Name(_) | ModifyKind::Data(_) | ModifyKind::Any) => {
            for path in event.paths {
                if changed.send(path).is_err() {
                    break;
                }
            }
        }
        EventKind::Modify(_) | EventKind::Access(_) | EventKind::Any | EventKind::Other => {}
    }
}

/// P5 guards BL-192 state publication and persistence: `arc-swap` publishes an
/// `Arc<Snapshot>` lock-free, `serde_json` writes and reads it back, and a
/// `tempfile` `NamedTempFile` in the target directory is `persist`ed over the
/// target as the atomic-replace primitive (tempfile default `getrandom`).
#[allow(dead_code)]
fn p5_publish_and_persist(
    state: &ArcSwap<Snapshot>,
    next: Snapshot,
    target: &Path,
) -> io::Result<Arc<Snapshot>> {
    state.store(Arc::new(next));
    let published: Arc<Snapshot> = state.load_full();
    let directory = target.parent().unwrap_or_else(|| Path::new("."));
    let mut staged = NamedTempFile::new_in(directory)?;
    serde_json::to_writer_pretty(&mut staged, &*published)?;
    staged.flush()?;
    staged.as_file().sync_all()?;
    staged.persist(target).map_err(|failure| failure.error)?;
    let reread: Snapshot = serde_json::from_slice(&std::fs::read(target)?)?;
    let current = state.load();
    if **current != reread {
        return Err(io::Error::other("persisted snapshot differs"));
    }
    Ok(Arc::new(reread))
}

/// P6 guards BL-192 diagnostics: `tracing` spans and event macros (`std`) under a
/// plain `tracing-subscriber` fmt subscriber (`fmt`, no `ansi`/`env-filter`),
/// both scoped (`with_default`) and as the process-wide default (`try_init`).
#[allow(dead_code)]
fn p6_tracing() -> Result<(), Box<dyn Error + Send + Sync + 'static>> {
    let scoped = tracing_subscriber::fmt()
        .with_ansi(false)
        .with_target(false)
        .with_max_level(tracing::Level::INFO)
        .with_writer(io::stderr)
        .finish();
    tracing::subscriber::with_default(scoped, || {
        let span = tracing::info_span!("observer", generation = 0_u64);
        let _entered = span.enter();
        tracing::info!(subject = "rust-observer-world", "snapshot published");
        tracing::debug!("not emitted at INFO");
    });
    tracing_subscriber::fmt()
        .with_ansi(false)
        .with_writer(io::stderr)
        .try_init()
}

/// Facts P7 reads for one observed process: pid, parent, executable, start time.
type ProcessFacts = (Pid, Option<Pid>, Option<PathBuf>, u64);

/// P7 (a) guards BL-192 process inspection: a sysinfo `System` (feature
/// `system`) refreshes all processes and one pid with exe retrieval, then reads
/// pid, parent, executable path and start time.
#[allow(dead_code)]
fn p7_process_inspection(observed: Pid) -> io::Result<Option<ProcessFacts>> {
    let mut system = System::new().map_err(io::Error::other)?;
    system.refresh_processes(ProcessesToUpdate::All, true);
    system.refresh_processes_specifics(
        ProcessesToUpdate::Some(&[observed]),
        true,
        ProcessRefreshKind::nothing().with_exe(UpdateKind::OnlyIfNotSet),
    );
    Ok(system.process(observed).map(|process| {
        (
            process.pid(),
            process.parent(),
            process.exe().map(Path::to_path_buf),
            process.start_time(),
        )
    }))
}

/// P7 (b) guards BL-192 shutdown and async file I/O: `tokio::signal::ctrl_c`
/// (`signal`), `tokio::fs` write/open/read (`fs`) with the `io-util`
/// `AsyncReadExt`/`AsyncWriteExt` extensions.
#[allow(dead_code)]
async fn p7_signal_and_files(path: &Path) -> io::Result<Vec<u8>> {
    tokio::fs::write(path, b"{}").await?;
    let mut appended = tokio::fs::OpenOptions::new()
        .append(true)
        .open(path)
        .await?;
    appended.write_all(b"\n").await?;
    appended.flush().await?;
    appended.sync_all().await?;
    let mut contents = Vec::new();
    tokio::fs::File::open(path)
        .await?
        .read_to_end(&mut contents)
        .await?;
    tokio::signal::ctrl_c().await?;
    Ok(contents)
}

/// P7 (c) guards the Win32 atomic-replace call (`Win32_Storage_FileSystem`):
/// `MoveFileExW` with `MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH`.
#[allow(dead_code)]
fn p7_replace_file(staged: &Path, target: &Path) -> io::Result<()> {
    let wide = |path: &Path| -> Vec<u16> {
        path.as_os_str()
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    };
    let (from, to) = (wide(staged), wide(target));
    // SAFETY: both buffers are NUL-terminated UTF-16 paths that outlive the call.
    let moved = unsafe {
        MoveFileExW(
            from.as_ptr(),
            to.as_ptr(),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
        )
    };
    if moved == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}
