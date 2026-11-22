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

use super::{RootKey, WATCH_TABLE};

/// FNV-1a 64 over `bytes`, continuing from `hash`.
pub fn fnv1a(mut hash: u64, bytes: &[u8]) -> u64 {
    for byte in bytes {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    hash
}

const FNV_OFFSET: u64 = 0xcbf2_9ce4_8422_2325;

/// `absent`, `dir`, or `len=<n>,fnv=<hex>` of one path.
pub fn file_identity(path: &Path) -> String {
    match std::fs::metadata(path) {
        Err(_) => "absent".into(),
        Ok(meta) if meta.is_dir() => "dir".into(),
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

/// The identity of one world's defining files under `root`: one FNV-1a 64 over
/// `<dir>/<file>=<file identity>` of every table row of the world, in table
/// order. Equal identities mean every defining file has the same bytes (or is
/// equally absent).
pub fn scope_identity(root: &Path, world: &str) -> String {
    let mut hash = FNV_OFFSET;
    for row in WATCH_TABLE.iter().filter(|row| row.world == world) {
        let dir = row_dir(root, row.dir);
        for file in row.files {
            let entry = format!("{}/{}={}\n", row.dir, file, file_identity(&dir.join(file)));
            hash = fnv1a(hash, entry.as_bytes());
        }
    }
    format!("fnv1a64:{hash:016x}")
}

/// `scope_identity` for the root that `env` names, if configured.
pub fn scope_identity_in(
    roots: &[(RootKey, PathBuf)],
    env: RootKey,
    world: &str,
) -> Option<String> {
    roots
        .iter()
        .find(|(key, _)| *key == env)
        .map(|(_, root)| scope_identity(root, world))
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
