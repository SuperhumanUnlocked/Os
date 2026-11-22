//! One writer per state directory, held by a named Windows mutex.
//!
//! The mutex `Global\epoptis-observer-state-<fnv1a64 of the canonical,
//! lowercased directory path>` exists exactly while a process holds a handle to
//! it. The kernel closes that handle when the process ends, however it ends, so
//! there is no lock file in the state directory and nothing stale survives a
//! crash. A second Observer (or `rebuild-state`) on the same directory finds the
//! mutex existing, or, when it was created by another account, cannot open it;
//! both refuse.

use std::io;
use std::os::windows::ffi::OsStrExt as _;
use std::path::Path;

use windows_sys::Win32::Foundation::{
    CloseHandle, ERROR_ACCESS_DENIED, ERROR_ALREADY_EXISTS, ERROR_FILE_NOT_FOUND, GetLastError,
    HANDLE,
};
use windows_sys::Win32::System::Threading::{
    CreateMutexW, OpenMutexW, SYNCHRONIZATION_SYNCHRONIZE,
};

pub struct InstanceLock {
    handle: HANDLE,
    name: String,
}

/// Why the lock was not taken.
#[derive(Debug)]
pub enum LockError {
    /// Another live process holds this directory.
    Held {
        name: String,
    },
    Io {
        name: String,
        error: io::Error,
    },
}

impl InstanceLock {
    /// Take the lock of the existing directory `dir`.
    pub fn acquire(dir: &Path) -> Result<Self, LockError> {
        let name = mutex_name(&std::fs::canonicalize(dir).map_err(|error| LockError::Io {
            name: dir.display().to_string(),
            error,
        })?);
        let wide = wide(&name);
        // SAFETY: `wide` is a NUL-terminated UTF-16 name that outlives the call;
        // null security attributes select the default descriptor.
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, wide.as_ptr()) };
        // SAFETY: reads the calling thread's last-error value, set by CreateMutexW.
        let last = unsafe { GetLastError() };
        if handle.is_null() {
            return Err(if last == ERROR_ACCESS_DENIED {
                LockError::Held { name }
            } else {
                LockError::Io {
                    name,
                    error: io::Error::from_raw_os_error(last as i32),
                }
            });
        }
        if last == ERROR_ALREADY_EXISTS {
            // SAFETY: `handle` is the valid handle CreateMutexW just returned.
            unsafe { CloseHandle(handle) };
            return Err(LockError::Held { name });
        }
        Ok(Self { handle, name })
    }

    pub fn name(&self) -> &str {
        &self.name
    }
}

impl Drop for InstanceLock {
    fn drop(&mut self) {
        // SAFETY: `handle` is owned by this value and closed exactly once.
        unsafe { CloseHandle(self.handle) };
    }
}

/// Whether a live process holds the lock of the existing directory `dir`
/// (the mutex exists). The check opens the mutex for the moment of the call.
pub fn is_held(dir: &Path) -> io::Result<bool> {
    let name = wide(&mutex_name(&std::fs::canonicalize(dir)?));
    // SAFETY: `name` is a NUL-terminated UTF-16 name that outlives the call.
    let handle = unsafe { OpenMutexW(SYNCHRONIZATION_SYNCHRONIZE, 0, name.as_ptr()) };
    if handle.is_null() {
        // SAFETY: reads the calling thread's last-error value, set by OpenMutexW.
        return match unsafe { GetLastError() } {
            ERROR_FILE_NOT_FOUND => Ok(false),
            // The mutex exists but belongs to another account: held.
            ERROR_ACCESS_DENIED => Ok(true),
            other => Err(io::Error::from_raw_os_error(other as i32)),
        };
    }
    // SAFETY: `handle` is the valid handle OpenMutexW just returned.
    unsafe { CloseHandle(handle) };
    Ok(true)
}

/// FNV-1a (64 bit) of a canonical directory path, lowercased: the
/// per-instance part of the lock name and of the stop event name.
pub(crate) fn directory_hash(canonical: &Path) -> u64 {
    let text = canonical.to_string_lossy().to_lowercase();
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for byte in text.as_bytes() {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    hash
}

/// The mutex name of a canonical directory path.
fn mutex_name(canonical: &Path) -> String {
    format!(
        "Global\\epoptis-observer-state-{:016x}",
        directory_hash(canonical)
    )
}

/// A NUL-terminated UTF-16 copy of `text`.
pub(crate) fn wide(text: &str) -> Vec<u16> {
    std::ffi::OsStr::new(text)
        .encode_wide()
        .chain(std::iter::once(0))
        .collect()
}
