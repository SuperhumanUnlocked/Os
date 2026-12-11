//! `Job::spawn` with real processes: the child is in the job before it runs,
//! a holder killed at that very point leaves nothing behind, a child outside
//! the job is refused, and the forced fallback still contains its child.

use std::io::{BufRead as _, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use sysinfo::{Pid, ProcessesToUpdate, System};
use windows_sys::Win32::Foundation::CloseHandle;
use windows_sys::Win32::System::JobObjects::IsProcessInJob;
use windows_sys::Win32::System::Threading::{OpenProcess, PROCESS_TERMINATE, TerminateProcess};

use super::{Job, seam};

/// The holder of `a_holder_killed_before_the_resume_leaves_no_child`: the
/// directory for its child's output files.
const HOLDER_ENV: &str = "EPOPTIS_OBSERVER_TEST_SPAWN_HOLDER_DIR";

/// A child that waits long enough to be seen: `ping` from the system directory.
fn waiting_child() -> String {
    let root = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    format!("\"{root}\\System32\\PING.EXE\" -n 600 127.0.0.1")
}

/// stdout and stderr files for a child, in `dir`.
fn outputs(dir: &Path) -> (std::fs::File, std::fs::File) {
    (
        std::fs::File::create(dir.join("stdout.txt")).unwrap(),
        std::fs::File::create(dir.join("stderr.txt")).unwrap(),
    )
}

fn spawn_in(dir: &Path, command_line: &str) -> std::io::Result<Job> {
    let (stdout, stderr) = outputs(dir);
    Job::spawn(command_line, dir, &environment(), &stdout, &stderr)
}

/// The environment a child needs to start (`SystemRoot`).
fn environment() -> Vec<(String, String)> {
    std::env::vars()
        .filter(|(name, _)| name.eq_ignore_ascii_case("SystemRoot"))
        .collect()
}

/// (pid, start time) of a live process.
fn identity(pid: u32) -> Option<(u32, u64)> {
    let mut system = System::new().expect("process snapshot");
    system.refresh_processes(ProcessesToUpdate::All, true);
    system
        .process(Pid::from_u32(pid))
        .map(|p| (pid, p.start_time()))
}

fn is_alive(process: (u32, u64)) -> bool {
    identity(process.0).is_some_and(|now| now == process)
}

/// Whether `process` ended within `within`; if not, the test ends it (no
/// process outlives a failing assertion) and answers false.
fn gone_within(process: (u32, u64), within: Duration) -> bool {
    let end = Instant::now() + within;
    while Instant::now() < end {
        if !is_alive(process) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    if is_alive(process) {
        // SAFETY: a handle opened for termination of the verified process and closed here.
        unsafe {
            let handle = OpenProcess(PROCESS_TERMINATE, 0, process.0);
            if !handle.is_null() {
                TerminateProcess(handle, 1);
                CloseHandle(handle);
            }
        }
    }
    false
}

/// What the seam saw between creation and resume: (pid, in this job).
type Seen = Arc<Mutex<Option<(u32, bool)>>>;

/// Records, between the child's creation and its resume, whether it is in the job.
fn record_membership() -> Seen {
    let seen: Seen = Arc::new(Mutex::new(None));
    let into = seen.clone();
    seam::set_after_create(Some(Box::new(move |job, process, pid| {
        let mut member = 0;
        // SAFETY: both handles are valid for the duration of this call (seam contract).
        let ok = unsafe { IsProcessInJob(process, job, &mut member) };
        *into.lock().unwrap() = Some((pid, ok != 0 && member != 0));
    })));
    seen
}

/// A child is created inside the job: it is a member before its thread is
/// resumed, the spawn says so, and closing the job ends it.
#[test]
fn a_child_is_in_the_job_before_it_runs() {
    let dir = tempfile::tempdir().unwrap();
    let seen = record_membership();
    let job = spawn_in(dir.path(), &waiting_child()).expect("spawned");
    seam::set_after_create(None);
    let (pid, member) = seen
        .lock()
        .unwrap()
        .expect("the seam ran before the resume");
    assert_eq!(pid, job.pid());
    assert!(member, "in the job before the resume");
    assert!(
        job.placed_at_creation(),
        "created inside the job, not assigned after"
    );
    assert_eq!(job.contains(pid), Some(true));
    let child = identity(pid).expect("the child runs");
    drop(job);
    assert!(
        gone_within(child, Duration::from_secs(15)),
        "the job's close ends the child"
    );
}

/// The launcher's interpreter (the lane's `.venv` python, which every spawn
/// site runs) accepts the job list: no fallback.
#[test]
fn the_lane_venv_python_is_created_inside_the_job() {
    let lane = Path::new(env!("CARGO_MANIFEST_DIR")).join(r"..\..\..");
    let python: PathBuf = lane.join(r".venv\Scripts\python.exe");
    assert!(python.is_file(), "{}", python.display());
    let dir = tempfile::tempdir().unwrap();
    let line = format!(
        "\"{}\" -c \"import time; time.sleep(60)\"",
        python.display()
    );
    let job = spawn_in(dir.path(), &line).expect("spawned");
    assert!(job.placed_at_creation(), "the job list was accepted");
    assert_eq!(job.contains(job.pid()), Some(true));
    let child = identity(job.pid()).expect("the child runs");
    drop(job);
    assert!(gone_within(child, Duration::from_secs(15)));
}

/// The holder of a spawn is killed outright at the point between the child's
/// creation and its resume (the seam stops it there, so no timing decides):
/// the kernel closes the job with the holder, and the suspended child ends.
#[test]
fn a_holder_killed_before_the_resume_leaves_no_child() {
    let dir = tempfile::tempdir().unwrap();
    let name = format!(
        "{}::spawn_holder",
        module_path!().trim_start_matches("epoptis_observer::")
    );
    let mut holder = Command::new(std::env::current_exe().unwrap())
        .args([
            name.as_str(),
            "--exact",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env(HOLDER_ENV, dir.path())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let stderr = holder.stderr.take().unwrap();
    let pid: u32 = BufReader::new(stderr)
        .lines()
        .map_while(Result::ok)
        .find_map(|line| {
            line.strip_prefix("CREATED ")
                .map(|p| p.trim().parse().unwrap())
        })
        .expect("the holder reports its created child");
    let child = identity(pid).expect("the created child exists");
    holder.kill().unwrap();
    holder.wait().unwrap();
    assert!(
        gone_within(child, Duration::from_secs(15)),
        "the child of a killed holder survived (pid {pid})"
    );
}

/// The killed holder: stops for good between creation and resume.
#[test]
#[ignore = "the killed holder of a_holder_killed_before_the_resume_leaves_no_child; started only by it"]
fn spawn_holder() {
    let Ok(dir) = std::env::var(HOLDER_ENV) else {
        return;
    };
    seam::set_after_create(Some(Box::new(|_job, _process, pid| {
        use std::io::Write as _;
        let mut err = std::io::stderr().lock();
        let _ = writeln!(err, "CREATED {pid}");
        let _ = err.flush();
        loop {
            std::thread::sleep(Duration::from_secs(3_600));
        }
    })));
    let _ = spawn_in(Path::new(&dir), &waiting_child());
}

/// A child that is not in the job after its creation is ended and the spawn
/// fails: nothing runs outside the job.
#[test]
fn a_child_outside_the_job_is_ended_and_the_spawn_fails() {
    let dir = tempfile::tempdir().unwrap();
    let seen = record_membership();
    seam::set_omit_job_list(true);
    let spawned = spawn_in(dir.path(), &waiting_child());
    seam::set_omit_job_list(false);
    seam::set_after_create(None);
    let (pid, member) = seen.lock().unwrap().expect("the seam ran");
    assert!(!member, "the switch kept the child out of the job");
    let child = identity(pid);
    let ended = child.is_none_or(|c| gone_within(c, Duration::from_secs(15)));
    let error = spawned
        .err()
        .expect("the spawn fails for a child outside its job");
    assert!(error.to_string().contains("not in its job"), "{error}");
    assert!(ended, "the child outside the job was ended (pid {pid})");
}

/// The fallback (create suspended, then assign), forced: the child is in the
/// job before its resume, and closing the job ends it.
#[test]
fn the_forced_fallback_still_contains_its_child() {
    let dir = tempfile::tempdir().unwrap();
    let seen = record_membership();
    seam::set_force_fallback(true);
    let job = spawn_in(dir.path(), &waiting_child());
    seam::set_force_fallback(false);
    seam::set_after_create(None);
    let job = job.expect("spawned through the fallback");
    let (pid, member) = seen.lock().unwrap().expect("the seam ran");
    assert!(
        !member,
        "the fallback creates outside the job, then assigns"
    );
    assert!(!job.placed_at_creation());
    assert_eq!(job.contains(pid), Some(true), "assigned before the resume");
    let child = identity(pid).expect("the child runs");
    drop(job);
    assert!(gone_within(child, Duration::from_secs(15)));
}
