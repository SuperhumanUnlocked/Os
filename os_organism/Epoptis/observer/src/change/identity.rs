//! Identities of defining files and watched directories, read-only.
//!
//! A file's identity is its content (length and FNV-1a 64 of the bytes), not its
//! timestamps: a rewrite with the same bytes, a read, an attribute change or an
//! NTFS tunnelled creation time is no change. A directory's identity is its
//! volume serial number and file index, so a directory moved away or deleted and
//! recreated under the same path is a different directory.

use std::fs::OpenOptions;
use std::os::windows::fs::OpenOptionsExt as _;
use std::os::windows::io::AsRawHandle as _;
use std::path::{Path, PathBuf};

use windows_sys::Win32::Storage::FileSystem::{
    BY_HANDLE_FILE_INFORMATION, FILE_FLAG_BACKUP_SEMANTICS, FILE_SHARE_DELETE, FILE_SHARE_READ,
    FILE_SHARE_WRITE, GetFileInformationByHandle,
};

use super::{RootKey, RootSet};

/// FNV-1a 64 over `bytes`, continuing from `hash`.
pub fn fnv1a(mut hash: u64, bytes: &[u8]) -> u64 {
    for byte in bytes {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    hash
}

pub const FNV_OFFSET: u64 = 0xcbf2_9ce4_8422_2325;

/// Files above this size (binaries such as `caddy.exe`) are identified by
/// length and last-write time instead of their bytes.
pub const CONTENT_IDENTITY_LIMIT: u64 = 1 << 20;

/// `absent`, `dir`, `len=<n>,fnv=<hex>` of one path, or `len=<n>,mtime=<ticks>`
/// above [`CONTENT_IDENTITY_LIMIT`].
pub fn file_identity(path: &Path) -> String {
    match std::fs::metadata(path) {
        Err(_) => "absent".into(),
        Ok(meta) if meta.is_dir() => "dir".into(),
        Ok(meta) if meta.len() > CONTENT_IDENTITY_LIMIT => {
            use std::os::windows::fs::MetadataExt as _;
            format!("len={},mtime={}", meta.len(), meta.last_write_time())
        }
        Ok(_) => match std::fs::read(path) {
            Ok(bytes) => format!("len={},fnv={:016x}", bytes.len(), fnv1a(FNV_OFFSET, &bytes)),
            Err(error) => format!("unreadable:{}", error.kind()),
        },
    }
}

/// The directory of a table row under `root`, with native separators.
pub fn row_dir(root: &Path, dir: &str) -> PathBuf {
    let mut path = root.to_path_buf();
    for part in dir.split('/').filter(|part| !part.is_empty()) {
        path.push(part);
    }
    path
}

/// The identity of one world's (or tool's) defining files in `env`: one
/// FNV-1a 64 over `<dir>/<file>=<file identity>` of every table row of the
/// world that applies to `env`, in table order. Equal identities mean every
/// defining file is unchanged (or equally absent).
pub fn scope_identity(roots: &RootSet, env: RootKey, world: &str) -> String {
    let mut hash = FNV_OFFSET;
    for (_, row, dir) in roots
        .rows(env)
        .into_iter()
        .filter(|(_, row, _)| row.world == world)
    {
        let relative = roots.relative_dir(env, row).unwrap_or_default();
        for file in row.files {
            let entry = format!("{relative}/{}={}\n", file, file_identity(&dir.join(file)));
            hash = fnv1a(hash, entry.as_bytes());
        }
    }
    format!("fnv1a64:{hash:016x}")
}

/// `absent`, or `file:<volume>:<file index>` of an existing file (a directory
/// is `dir`): the identity of a database file. Create, delete, replace
/// (a rename over it) and rename change it; an ordinary write to the file,
/// its `-wal` or its `-shm` does not. No content is read and the file is not
/// opened as a database: the handle has no read or write access and shares
/// everything.
pub fn file_index_identity(path: &Path) -> String {
    let Ok(handle) = OpenOptions::new()
        .access_mode(0)
        .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS)
        .open(path)
    else {
        return "absent".into();
    };
    if handle.metadata().map(|m| m.is_dir()).unwrap_or(false) {
        return "dir".into();
    }
    // SAFETY: an all-zero BY_HANDLE_FILE_INFORMATION is a valid value to be
    // overwritten; the handle is open for the duration of the call.
    let mut info: BY_HANDLE_FILE_INFORMATION = unsafe { std::mem::zeroed() };
    // SAFETY: `handle` is a valid open handle and `info` is a writable struct.
    if unsafe { GetFileInformationByHandle(handle.as_raw_handle(), &mut info) } == 0 {
        return "unreadable".into();
    }
    format!(
        "file:{:08x}:{:016x}",
        info.dwVolumeSerialNumber,
        (u64::from(info.nFileIndexHigh) << 32) | u64::from(info.nFileIndexLow)
    )
}

/// The identity of the database scope: one FNV-1a 64 over the own root's
/// directory identity (a production `current` pointer that resolves to
/// another release, i.e. a generation switch, changes it) and every watched
/// database file's [`file_index_identity`], in order.
pub fn database_identity(root: Option<&Path>, files: &[PathBuf]) -> String {
    let mut hash = FNV_OFFSET;
    let root = root.and_then(dir_identity);
    hash = fnv1a(hash, format!("root={root:?}\n").as_bytes());
    for file in files {
        let entry = format!("{}={}\n", file.display(), file_index_identity(file));
        hash = fnv1a(hash, entry.as_bytes());
    }
    format!("fnv1a64:{hash:016x}")
}

/// (volume serial, file index) of an existing directory, `None` otherwise.
/// Opens a handle without read or write access, sharing everything, so it never
/// blocks a writer or a delete.
pub fn dir_identity(path: &Path) -> Option<(u32, u64)> {
    let handle = OpenOptions::new()
        .access_mode(0)
        .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS)
        .open(path)
        .ok()?;
    if !handle.metadata().ok()?.is_dir() {
        return None;
    }
    // SAFETY: an all-zero BY_HANDLE_FILE_INFORMATION is a valid value to be
    // overwritten; the handle is open for the duration of the call.
    let mut info: BY_HANDLE_FILE_INFORMATION = unsafe { std::mem::zeroed() };
    // SAFETY: `handle` is a valid open handle and `info` is a writable struct.
    let ok = unsafe { GetFileInformationByHandle(handle.as_raw_handle(), &mut info) };
    (ok != 0).then(|| {
        (
            info.dwVolumeSerialNumber,
            (u64::from(info.nFileIndexHigh) << 32) | u64::from(info.nFileIndexLow),
        )
    })
}
