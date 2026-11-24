//! Orderly stop from outside: a named, per-instance Windows
//! event.
//!
//! A running Observer creates `Local\epoptis-observer-stop-<hash>` right after
//! it took its state directory's single-writer lock; `<hash>` is the same
//! per-directory hash as the lock's (`state::lock`), so the name is bound to
//! exactly one instance (two instances never share a `state_dir`). The name is
//! session-local: only processes of the same logon session can open it. The
//! event is manual-reset and created unsignaled; the run loop checks it and,
//! when it is set, runs the same orderly shutdown as Ctrl+C.
//!
//! `stop` only opens the event (`OpenEventW`), never creates it: no instance
//! running means no event, and `stop` leaves none behind. After setting it,
//! `stop` waits until the instance's lock is released (`state::lock::is_held`),
//! which the kernel does when the Observer process ends. This is a technical
//! mechanism, not authentication; MainHost stays the lifecycle owner.

use std::io;
use std::path::Path;
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{
    CloseHandle, ERROR_ALREADY_EXISTS, ERROR_FILE_NOT_FOUND, GetLastError, HANDLE, WAIT_OBJECT_0,
};
use windows_sys::Win32::System::Threading::{
    CreateEventW, EVENT_MODIFY_STATE, OpenEventW, ResetEvent, SetEvent, WaitForSingleObject,
};

use crate::state::lock;

/// The event name of the existing state directory `state_dir`.
pub fn event_name(state_dir: &Path) -> io::Result<String> {
    Ok(canonical_event_name(&std::fs::canonicalize(state_dir)?))
}

/// The event name of a canonical state directory path (`\\?\` prefix included).
fn canonical_event_name(canonical: &Path) -> String {
    format!(
        "Local\\epoptis-observer-stop-{:016x}",
        lock::directory_hash(canonical)
    )
}

/// The running instance's own stop event.
pub struct StopEvent {
    handle: HANDLE,
    name: String,
}

impl StopEvent {
    /// Create the event of `state_dir`. Call only while holding its lock. An
    /// event that already exists (a `stop` still holding a handle from the
    /// previous run) is reset, so an old request never stops this run.
    pub fn create(state_dir: &Path) -> io::Result<Self> {
        let name = event_name(state_dir)?;
        let wide = lock::wide(&name);
        // SAFETY: `wide` is a NUL-terminated UTF-16 name that outlives the
        // call; null attributes select the default descriptor.
        let handle = unsafe { CreateEventW(std::ptr::null(), 1, 0, wide.as_ptr()) };
        // SAFETY: reads the calling thread's last-error value, set by CreateEventW.
        let last = unsafe { GetLastError() };
        if handle.is_null() {
            return Err(io::Error::from_raw_os_error(last as i32));
        }
        if last == ERROR_ALREADY_EXISTS {
            // SAFETY: `handle` is the valid event handle just returned.
            unsafe { ResetEvent(handle) };
        }
        Ok(Self { handle, name })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    /// Whether a `stop` has set the event.
    pub fn is_set(&self) -> bool {
        // SAFETY: `handle` is a valid event handle owned by this value.
        unsafe { WaitForSingleObject(self.handle, 0) == WAIT_OBJECT_0 }
    }
}

impl Drop for StopEvent {
    fn drop(&mut self) {
        // SAFETY: `handle` is owned by this value and closed exactly once.
        unsafe { CloseHandle(self.handle) };
    }
}

/// What a stop request found.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stopped {
    /// The instance ended within the wait.
    Ended,
    /// No instance of this state directory is running (no event exists).
    NotRunning,
    /// The event was set, but the instance still holds its lock.
    StillRunning,
}

/// How often `request` checks whether the instance is gone.
const POLL: Duration = Duration::from_millis(100);

/// Signal the instance of `state_dir` and wait at most `wait` until it is
/// gone. Never creates the event.
pub fn request(state_dir: &Path, wait: Duration) -> io::Result<Stopped> {
    if !state_dir.is_dir() {
        return Ok(Stopped::NotRunning);
    }
    let wide = lock::wide(&event_name(state_dir)?);
    // SAFETY: `wide` is a NUL-terminated UTF-16 name that outlives the call.
    let handle = unsafe { OpenEventW(EVENT_MODIFY_STATE, 0, wide.as_ptr()) };
    if handle.is_null() {
        // SAFETY: reads the calling thread's last-error value, set by OpenEventW.
        return match unsafe { GetLastError() } {
            ERROR_FILE_NOT_FOUND => Ok(Stopped::NotRunning),
            other => Err(io::Error::from_raw_os_error(other as i32)),
        };
    }
    // SAFETY: `handle` is the valid event handle just opened; closed once here.
    let set = unsafe {
        let set = SetEvent(handle);
        CloseHandle(handle);
        set
    };
    if set == 0 {
        return Err(io::Error::last_os_error());
    }
    let end = Instant::now() + wait;
    loop {
        if !lock::is_held(state_dir)? {
            return Ok(Stopped::Ended);
        }
        if Instant::now() >= end {
            return Ok(Stopped::StillRunning);
        }
        std::thread::sleep(POLL);
    }
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    /// The shared vector of the stop-event name rule. The lane command's `probe`
    /// (`Invoke-Observer.ps1`) derives the same name; its test
    /// (`dependency_reporting/tests/test_world_state.py`) pins the same pair.
    #[test]
    fn the_event_name_of_a_canonical_state_dir_is_the_shared_vector() {
        assert_eq!(
            super::canonical_event_name(Path::new(r"\\?\D:\Gepetto_State\epoptis\observer")),
            r"Local\epoptis-observer-stop-92ef138555cfb39e"
        );
    }
}
