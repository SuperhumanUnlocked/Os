//! Crash-test pause points.
//!
//! In the crate's own unit-test build a point named by the environment variable
//! [`PAUSE_ENV`] (`<phase>:<step>`) prints `PAUSED <phase>:<step>` on stderr and
//! sleeps until the process is killed, so a test can kill a real process at an
//! exact step of a commit. In every other build, the release binary included,
//! [`point`] is an empty function: the variable is never read.

#[cfg(test)]
pub const PAUSE_ENV: &str = "EPOPTIS_OBSERVER_TEST_PAUSE_AT";

#[cfg(test)]
pub fn point(phase: &str, step: &str) {
    use std::io::Write as _;
    let name = format!("{phase}:{step}");
    if std::env::var(PAUSE_ENV).ok().as_deref() == Some(name.as_str()) {
        let mut err = std::io::stderr().lock();
        let _ = writeln!(err, "PAUSED {name}");
        let _ = err.flush();
        loop {
            std::thread::sleep(std::time::Duration::from_secs(3_600));
        }
    }
}

#[cfg(not(test))]
#[inline(always)]
pub fn point(_phase: &str, _step: &str) {}
