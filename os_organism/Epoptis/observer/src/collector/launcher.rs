//! The launcher and its identity.
//!
//! The collector reproduces what `<launcher_root>\os_organism\Epoptis\
//! dependency_reporting\Invoke-DependencyReport.ps1` does and starts
//! `<launcher_root>\.venv\Scripts\python.exe` itself; the
//! script stays the operator's manual entry and part of the identity.
//!
//! The launcher's identity is one FNV-1a 64 over, in this order:
//! the interpreter (`.venv\pyvenv.cfg`, `.venv\Scripts\python.exe`), the
//! reporter's sources (every `*.py`, `*.yaml`, `*.ps1` directly in the
//! reporter directory) and the `RECORD` of its two imported distributions
//! (`packaging`, `PyYAML`) in `.venv\Lib\site-packages`. Each entry is its
//! relative path and its file identity (length + content hash, `absent` when
//! missing). It is taken before and after every run; a difference discards
//! the result.

use std::path::{Path, PathBuf};

use crate::change::identity::{FNV_OFFSET, file_identity, fnv1a};

pub const REPORTER_DIR: &str = r"os_organism\Epoptis\dependency_reporting";
/// What the launcher sets up and the collector reproduces; the parity
/// test binds each to `Invoke-DependencyReport.ps1`.
pub const VENV_DIR: &str = ".venv";
pub const INTERPRETER: &str = r"Scripts\python.exe";
pub const MODULE: &str = "os_organism.Epoptis.dependency_reporting.report";
pub const REMOVED_VARIABLES: [&str; 7] = [
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "VIRTUAL_ENV",
    "UV_PROJECT",
    "UV_PROJECT_ENVIRONMENT",
    "PYTHONDONTWRITEBYTECODE",
];
pub const SET_VARIABLE: (&str, &str) = ("PYTHONDONTWRITEBYTECODE", "1");
pub const LAUNCHER_SCRIPT: &str = "Invoke-DependencyReport.ps1";
const DISTRIBUTIONS: [&str; 2] = ["packaging-", "pyyaml-"];

/// The interpreter the launcher runs: `<launcher_root>\.venv\Scripts\python.exe`.
pub fn interpreter(launcher_root: &Path) -> PathBuf {
    launcher_root.join(VENV_DIR).join(INTERPRETER)
}

/// The Observer's environment minus [`REMOVED_VARIABLES`] (names compared
/// case-insensitively, as Windows does), plus [`SET_VARIABLE`].
pub fn environment() -> Vec<(String, String)> {
    environment_from(std::env::vars_os())
}

/// [`environment`] of the given variables (`ambient`: the Observer's own).
pub fn environment_from(
    ambient: impl IntoIterator<Item = (std::ffi::OsString, std::ffi::OsString)>,
) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = ambient
        .into_iter()
        .filter_map(|(name, value)| Some((name.into_string().ok()?, value.into_string().ok()?)))
        .filter(|(name, _)| {
            !REMOVED_VARIABLES
                .iter()
                .any(|removed| removed.eq_ignore_ascii_case(name))
        })
        .collect();
    out.push((SET_VARIABLE.0.to_string(), SET_VARIABLE.1.to_string()));
    out
}

/// The directories whose recent writes mean the launcher is being installed.
pub fn install_dirs(launcher_root: &Path) -> Vec<PathBuf> {
    let venv = launcher_root.join(".venv");
    vec![venv.join("Lib").join("site-packages"), venv]
}

/// The files that make up the launcher, relative to `launcher_root`.
pub fn files(launcher_root: &Path) -> Vec<PathBuf> {
    let mut out = vec![
        PathBuf::from(r".venv\pyvenv.cfg"),
        PathBuf::from(r".venv\Scripts\python.exe"),
    ];
    let mut sources: Vec<PathBuf> = std::fs::read_dir(launcher_root.join(REPORTER_DIR))
        .into_iter()
        .flatten()
        .flatten()
        .filter(|entry| entry.file_type().is_ok_and(|t| t.is_file()))
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .filter(|name| {
            let lower = name.to_ascii_lowercase();
            [".py", ".yaml", ".ps1"]
                .iter()
                .any(|ext| lower.ends_with(ext))
        })
        .map(|name| Path::new(REPORTER_DIR).join(name))
        .collect();
    sources.sort();
    out.extend(sources);
    let site = Path::new(r".venv\Lib\site-packages");
    for prefix in DISTRIBUTIONS {
        let mut found: Vec<PathBuf> = std::fs::read_dir(launcher_root.join(site))
            .into_iter()
            .flatten()
            .flatten()
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .filter(|name| {
                let lower = name.to_ascii_lowercase();
                lower.starts_with(prefix) && lower.ends_with(".dist-info")
            })
            .map(|name| site.join(name).join("RECORD"))
            .collect();
        found.sort();
        if found.is_empty() {
            found.push(site.join(format!("{prefix}*.dist-info")).join("RECORD"));
        }
        out.extend(found);
    }
    out
}

/// The launcher identity of `launcher_root`.
pub fn identity(launcher_root: &Path) -> String {
    let mut hash = FNV_OFFSET;
    for file in files(launcher_root) {
        let entry = format!(
            "{}={}\n",
            file.display(),
            file_identity(&launcher_root.join(&file))
        );
        hash = fnv1a(hash, entry.as_bytes());
    }
    format!("fnv1a64:{hash:016x}")
}
