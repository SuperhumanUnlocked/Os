//! A child process tree in a Windows Job Object.
//!
//! The child is created suspended and inside the job
//! (`PROC_THREAD_ATTRIBUTE_JOB_LIST`): there is no moment at which it exists
//! outside the job, so an Observer killed outright at any instant of the
//! spawn leaves no child behind. Its membership is verified before its thread
//! is resumed; a child that is not in the job is ended and the spawn fails.
//! Only when creation is refused because of the job list (`ERROR_ACCESS_DENIED`,
//! as for an App Execution Alias such as the `pwsh` alias) does the fallback
//! run: created suspended outside the job, assigned, verified, resumed. The
//! fallback keeps the old window: an Observer killed between that creation
//! and the assign leaves a suspended child outside every job of its own,
//! which nothing ends. Every spawn site runs the launcher's
//! `.venv\Scripts\python.exe`, which accepts the job list, so none takes the
//! fallback. No thread of the child runs, and no descendant can start, before
//! the job holds it; every descendant it starts is in the job too, unless a
//! packaged (MSIX) program among them starts children outside its package,
//! which leave every job. The job is `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`:
//! when its only handle closes, which the kernel does when the Observer dies
//! however it dies, every process in it ends. [`Job::terminate`] ends them explicitly (deadline,
//! shutdown). The child inherits exactly its three standard handles
//! (`PROC_THREAD_ATTRIBUTE_HANDLE_LIST`), so neither the job handle nor the
//! state lock leaks into the tree, and gets the environment block it is given.
//! It shares the Observer's console in its own process group, so a Ctrl+C at
//! the console reaches the Observer, which ends the tree, and not the tree
//! directly.
//!
//! [`Job::track`] is the safety net and the measuring instrument: it records
//! every descendant it sees (by parent process, each call) with its image name
//! and whether it was in the job when first seen, sums the tree's CPU and
//! working set, and [`Job::terminate`] ends the recorded descendants that are
//! still the same processes, too.

use std::ffi::{OsStr, c_void};
use std::fs::File;
use std::io;
use std::os::windows::ffi::OsStrExt as _;
use std::os::windows::io::AsRawHandle as _;
use std::path::Path;
use std::ptr::{null, null_mut};
use std::time::Duration;

use windows_sys::Win32::Foundation::{
    CloseHandle, ERROR_ACCESS_DENIED, HANDLE, HANDLE_FLAG_INHERIT, SetHandleInformation,
    WAIT_OBJECT_0,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, IsProcessInJob, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
    QueryInformationJobObject, SetInformationJobObject, TerminateJobObject,
};
use windows_sys::Win32::System::Threading::{
    CREATE_NEW_PROCESS_GROUP, CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT, CreateProcessW,
    DeleteProcThreadAttributeList, EXTENDED_STARTUPINFO_PRESENT, GetExitCodeProcess,
    InitializeProcThreadAttributeList, LPPROC_THREAD_ATTRIBUTE_LIST, OpenProcess,
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST, PROC_THREAD_ATTRIBUTE_JOB_LIST, PROCESS_INFORMATION,
    PROCESS_TERMINATE, ResumeThread, STARTF_USESTDHANDLES, STARTUPINFOEXW, TerminateProcess,
    UpdateProcThreadAttribute, WaitForSingleObject,
};

/// CPU and memory of everything that ran in a job.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct JobUsage {
    /// User + kernel time of every process that ran in the job.
    pub cpu: Duration,
    /// Peak committed memory of the job as a whole, bytes.
    pub peak_memory: u64,
    pub processes: u32,
    pub active: u32,
}

/// One descendant seen by [`Job::track`].
#[derive(Debug, Clone, PartialEq, Eq)]
struct Tracked {
    pid: u32,
    started: u64,
    image: String,
    /// Outside the job when first seen.
    outside: bool,
    /// The largest accumulated CPU time seen, milliseconds.
    cpu_ms: u64,
}

/// One image among the descendants: how many were in and outside the job
/// when first seen.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ImageCount {
    pub image: String,
    pub in_job: usize,
    pub outside: usize,
}

/// What tracking saw of the whole tree.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct TreeUsage {
    pub descendants: usize,
    pub outside: usize,
    /// Per image, sorted by name.
    pub images: Vec<ImageCount>,
    /// CPU of the descendants outside the job (the job's own is in [`JobUsage`]).
    pub outside_cpu: Duration,
    /// The largest summed working set of the tree in one sample, bytes.
    pub peak_memory: u64,
}

/// A process tree running in its own kill-on-close job.
pub struct Job {
    job: HANDLE,
    process: HANDLE,
    pid: u32,
    /// Created inside the job (the job list); false: the fallback assigned it.
    placed_at_creation: bool,
    /// Every descendant seen.
    tracked: Vec<Tracked>,
    /// The largest working set of the whole tree seen in one sample, bytes.
    peak_tree_memory: u64,
}

// SAFETY: the handles are owned by this value and used only through it.
unsafe impl Send for Job {}

impl Job {
    /// Start `command_line` (its first token the program, resolved by the
    /// caller) in `cwd` with exactly `environment`, stdin from NUL and
    /// stdout/stderr into the files.
    pub fn spawn(
        command_line: &str,
        cwd: &Path,
        environment: &[(String, String)],
        stdout: &File,
        stderr: &File,
    ) -> io::Result<Self> {
        let nothing = File::open("NUL")?;
        Self::spawn_reading(command_line, cwd, environment, &nothing, stdout, stderr)
    }

    /// [`Job::spawn`] with `stdin` instead of NUL.
    pub fn spawn_reading(
        command_line: &str,
        cwd: &Path,
        environment: &[(String, String)],
        stdin: &File,
        stdout: &File,
        stderr: &File,
    ) -> io::Result<Self> {
        // SAFETY: null attributes and name create an unnamed job.
        let job = unsafe { CreateJobObjectW(null(), null()) };
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        // Owned from here: every early return closes the job handle.
        let mut job = Self {
            job,
            process: null_mut(),
            pid: 0,
            placed_at_creation: false,
            tracked: Vec::new(),
            peak_tree_memory: 0,
        };
        // SAFETY: an all-zero JOBOBJECT_EXTENDED_LIMIT_INFORMATION is valid.
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { std::mem::zeroed() };
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        // SAFETY: `limits` is a valid struct of the stated size for this class.
        let ok = unsafe {
            SetInformationJobObject(
                job.job,
                JobObjectExtendedLimitInformation,
                (&raw const limits).cast(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )
        };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        let handles: [HANDLE; 3] = [
            stdin.as_raw_handle(),
            stdout.as_raw_handle(),
            stderr.as_raw_handle(),
        ];
        for handle in handles {
            // SAFETY: each handle is an open file handle owned by this frame or the caller.
            if unsafe { SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT) }
                == 0
            {
                return Err(io::Error::last_os_error());
            }
        }

        let request = Request {
            command_line,
            cwd,
            environment,
            handles: &handles,
        };
        // Inside the job from its creation (the job list); only a creation
        // refused for the job list takes the fallback: created outside the
        // job, assigned below before it runs.
        let mut placed_at_creation = !seam::force_fallback();
        let info = match create_suspended(&request, placed_at_creation.then_some(job.job)) {
            Err(error)
                if placed_at_creation
                    && error.raw_os_error() == Some(ERROR_ACCESS_DENIED as i32) =>
            {
                placed_at_creation = false;
                create_suspended(&request, None)?
            }
            created => created?,
        };
        seam::after_create(job.job, info.hProcess, info.dwProcessId);
        // The process is suspended: no thread of it has run, so it cannot
        // have started a descendant yet. In the job (the fallback assigns it
        // now), verified, then run: a child that is not in the job is ended
        // and never runs.
        // SAFETY: valid handles from CreateProcessW and this job.
        unsafe {
            let placed =
                if placed_at_creation || AssignProcessToJobObject(job.job, info.hProcess) != 0 {
                    membership(job.job, info.hProcess)
                } else {
                    Err(io::Error::last_os_error())
                };
            if let Err(error) = placed {
                TerminateProcess(info.hProcess, 1);
                CloseHandle(info.hThread);
                CloseHandle(info.hProcess);
                return Err(error);
            }
            ResumeThread(info.hThread);
            CloseHandle(info.hThread);
        }
        job.process = info.hProcess;
        job.pid = info.dwProcessId;
        job.placed_at_creation = placed_at_creation;
        Ok(job)
    }

    /// Whether the child was created inside the job (false: the fallback
    /// assigned it before it ran).
    pub fn placed_at_creation(&self) -> bool {
        self.placed_at_creation
    }

    pub fn pid(&self) -> u32 {
        self.pid
    }

    /// The child's exit code once it has exited.
    pub fn exit_code(&self) -> Option<u32> {
        // SAFETY: `process` is a valid process handle owned by this value.
        if unsafe { WaitForSingleObject(self.process, 0) } != WAIT_OBJECT_0 {
            return None;
        }
        let mut code = 0u32;
        // SAFETY: as above; `code` is writable.
        (unsafe { GetExitCodeProcess(self.process, &mut code) } != 0).then_some(code)
    }

    /// The child's exit code, waiting at most `timeout` for it.
    pub fn wait(&self, timeout: Duration) -> Option<u32> {
        let millis = u32::try_from(timeout.as_millis()).unwrap_or(u32::MAX);
        // SAFETY: `process` is a valid process handle owned by this value.
        unsafe { WaitForSingleObject(self.process, millis) };
        self.exit_code()
    }

    /// Record every descendant of the child now alive (parent chain).
    pub fn track(&mut self) {
        let Ok(mut system) = sysinfo::System::new() else {
            return;
        };
        system.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
        let mut tree = vec![self.pid];
        let mut index = 0;
        while index < tree.len() {
            let parent = sysinfo::Pid::from_u32(tree[index]);
            for (pid, process) in system.processes() {
                if process.parent() == Some(parent) && !tree.contains(&pid.as_u32()) {
                    tree.push(pid.as_u32());
                }
            }
            index += 1;
        }
        let mut memory = 0;
        for (position, pid) in tree.into_iter().enumerate() {
            let Some(process) = system.process(sysinfo::Pid::from_u32(pid)) else {
                continue;
            };
            memory += process.memory();
            if position == 0 {
                continue;
            }
            let started = process.start_time();
            let cpu_ms = process.accumulated_cpu_time();
            match self
                .tracked
                .iter_mut()
                .find(|t| t.pid == pid && t.started == started)
            {
                Some(known) => known.cpu_ms = known.cpu_ms.max(cpu_ms),
                None => {
                    let outside = self.contains(pid) == Some(false);
                    self.tracked.push(Tracked {
                        pid,
                        started,
                        image: process.name().to_string_lossy().into_owned(),
                        outside,
                        cpu_ms,
                    });
                }
            }
        }
        self.peak_tree_memory = self.peak_tree_memory.max(memory);
    }

    /// What tracking saw of the tree.
    pub fn tree_usage(&self) -> TreeUsage {
        let outside: Vec<&Tracked> = self.tracked.iter().filter(|t| t.outside).collect();
        let mut images: Vec<ImageCount> = Vec::new();
        for tracked in &self.tracked {
            let index = match images
                .iter()
                .position(|i| i.image.eq_ignore_ascii_case(&tracked.image))
            {
                Some(index) => index,
                None => {
                    images.push(ImageCount {
                        image: tracked.image.clone(),
                        ..ImageCount::default()
                    });
                    images.len() - 1
                }
            };
            if tracked.outside {
                images[index].outside += 1;
            } else {
                images[index].in_job += 1;
            }
        }
        images.sort_by_key(|a| a.image.to_lowercase());
        TreeUsage {
            descendants: self.tracked.len(),
            outside: outside.len(),
            images,
            outside_cpu: Duration::from_millis(outside.iter().map(|t| t.cpu_ms).sum()),
            peak_memory: self.peak_tree_memory,
        }
    }

    /// End every process in the job, and every tracked descendant that is
    /// still the same process.
    pub fn terminate(&mut self) {
        // SAFETY: `job` is a valid job handle owned by this value.
        unsafe { TerminateJobObject(self.job, 1) };
        self.track();
        let Ok(mut system) = sysinfo::System::new() else {
            return;
        };
        system.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
        for tracked in &self.tracked {
            if system
                .process(sysinfo::Pid::from_u32(tracked.pid))
                .is_some_and(|p| p.start_time() == tracked.started)
            {
                // SAFETY: a handle opened for termination and closed here.
                unsafe {
                    let handle = OpenProcess(PROCESS_TERMINATE, 0, tracked.pid);
                    if !handle.is_null() {
                        TerminateProcess(handle, 1);
                        CloseHandle(handle);
                    }
                }
            }
        }
    }

    pub fn usage(&self) -> JobUsage {
        // SAFETY: zeroed structs are valid output storage of the stated sizes.
        unsafe {
            let mut basic: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION = std::mem::zeroed();
            let mut extended: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            QueryInformationJobObject(
                self.job,
                JobObjectBasicAccountingInformation,
                (&raw mut basic).cast(),
                size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32,
                null_mut(),
            );
            QueryInformationJobObject(
                self.job,
                JobObjectExtendedLimitInformation,
                (&raw mut extended).cast(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                null_mut(),
            );
            let ticks = (basic.TotalUserTime + basic.TotalKernelTime).max(0) as u64;
            JobUsage {
                cpu: Duration::from_nanos(ticks * 100),
                peak_memory: extended.PeakJobMemoryUsed as u64,
                processes: basic.TotalProcesses,
                active: basic.ActiveProcesses,
            }
        }
    }
}

impl Drop for Job {
    fn drop(&mut self) {
        // SAFETY: the handles are owned by this value and closed exactly once;
        // closing the job's last handle ends every process in it.
        unsafe {
            if !self.process.is_null() {
                CloseHandle(self.process);
            }
            CloseHandle(self.job);
        }
    }
}

/// A `CREATE_UNICODE_ENVIRONMENT` block: `name=value\0` per variable, sorted
/// case-insensitively by name, then a final `\0`.
fn environment_block(environment: &[(String, String)]) -> Vec<u16> {
    let mut sorted: Vec<&(String, String)> = environment.iter().collect();
    sorted.sort_by_key(|a| a.0.to_uppercase());
    let mut block = Vec::new();
    for (name, value) in sorted {
        block.extend(OsStr::new(&format!("{name}={value}")).encode_wide());
        block.push(0);
    }
    if block.is_empty() {
        block.push(0);
    }
    block.push(0);
    block
}

fn wide(text: &OsStr) -> Vec<u16> {
    text.encode_wide().chain(std::iter::once(0)).collect()
}

/// What a child is created with.
struct Request<'a> {
    command_line: &'a str,
    cwd: &'a Path,
    environment: &'a [(String, String)],
    /// stdin, stdout, stderr: inheritable, and the only handles inherited.
    handles: &'a [HANDLE; 3],
}

/// Create the child suspended, inheriting exactly the request's three
/// handles; with `job`, inside that job from its creation
/// (`PROC_THREAD_ATTRIBUTE_JOB_LIST`), so there is no moment at which it
/// exists outside the job.
fn create_suspended(request: &Request, job: Option<HANDLE>) -> io::Result<PROCESS_INFORMATION> {
    let job = job.filter(|_| !seam::omit_job_list());
    let jobs: [HANDLE; 1] = [job.unwrap_or(null_mut())];
    let count = if job.is_some() { 2 } else { 1 };
    let mut size = 0usize;
    // SAFETY: the documented size query (null list) for `count` attributes.
    unsafe { InitializeProcThreadAttributeList(null_mut(), count, 0, &mut size) };
    let mut list_storage = vec![0u8; size];
    let list: LPPROC_THREAD_ATTRIBUTE_LIST = list_storage.as_mut_ptr().cast();
    // SAFETY: `list` points to `size` writable bytes.
    if unsafe { InitializeProcThreadAttributeList(list, count, 0, &mut size) } == 0 {
        return Err(io::Error::last_os_error());
    }
    let result = (|| {
        // SAFETY: `list` is initialized; `handles` outlives the
        // CreateProcessW call below, as the attribute list requires.
        unsafe {
            if UpdateProcThreadAttribute(
                list,
                0,
                PROC_THREAD_ATTRIBUTE_HANDLE_LIST as usize,
                request.handles.as_ptr().cast::<c_void>(),
                size_of_val(request.handles),
                null_mut(),
                null(),
            ) == 0
            {
                return Err(io::Error::last_os_error());
            }
        }
        if job.is_some() {
            // SAFETY: `list` is initialized for two attributes; `jobs`
            // outlives the CreateProcessW call below.
            unsafe {
                if UpdateProcThreadAttribute(
                    list,
                    0,
                    PROC_THREAD_ATTRIBUTE_JOB_LIST as usize,
                    jobs.as_ptr().cast::<c_void>(),
                    size_of_val(&jobs),
                    null_mut(),
                    null(),
                ) == 0
                {
                    return Err(io::Error::last_os_error());
                }
            }
        }
        // SAFETY: an all-zero STARTUPINFOEXW is valid before the fields are set.
        let mut startup: STARTUPINFOEXW = unsafe { std::mem::zeroed() };
        startup.StartupInfo.cb = size_of::<STARTUPINFOEXW>() as u32;
        startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
        startup.StartupInfo.hStdInput = request.handles[0];
        startup.StartupInfo.hStdOutput = request.handles[1];
        startup.StartupInfo.hStdError = request.handles[2];
        startup.lpAttributeList = list;
        let mut command = wide(OsStr::new(request.command_line));
        let block = environment_block(request.environment);
        let directory = wide(request.cwd.as_os_str());
        // SAFETY: an all-zero PROCESS_INFORMATION is valid output storage.
        let mut info: PROCESS_INFORMATION = unsafe { std::mem::zeroed() };
        // SAFETY: every pointer is a valid NUL-terminated UTF-16 buffer or a
        // struct that lives across the call; handles are inheritable.
        let created = unsafe {
            CreateProcessW(
                null(),
                command.as_mut_ptr(),
                null(),
                null(),
                1,
                EXTENDED_STARTUPINFO_PRESENT
                    | CREATE_NEW_PROCESS_GROUP
                    | CREATE_SUSPENDED
                    | CREATE_UNICODE_ENVIRONMENT,
                block.as_ptr().cast(),
                directory.as_ptr(),
                &raw const startup.StartupInfo,
                &mut info,
            )
        };
        if created == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(info)
    })();
    // SAFETY: `list` was initialized above and is not used after this.
    unsafe { DeleteProcThreadAttributeList(list) };
    result
}

/// `Ok` when `process` is in `job`; an error when it is not, or when that
/// cannot be read.
fn membership(job: HANDLE, process: HANDLE) -> io::Result<()> {
    let mut member = 0;
    // SAFETY: valid handles owned by the caller; `member` is writable.
    if unsafe { IsProcessInJob(process, job, &mut member) } == 0 {
        return Err(io::Error::last_os_error());
    }
    if member == 0 {
        return Err(io::Error::other(
            "the child is not in its job after its creation; it was ended",
        ));
    }
    Ok(())
}

/// The switches of [`Job::spawn`]: constants in the Observer.
#[cfg(not(test))]
mod seam {
    use windows_sys::Win32::Foundation::HANDLE;

    pub fn force_fallback() -> bool {
        false
    }

    pub fn omit_job_list() -> bool {
        false
    }

    pub fn after_create(_job: HANDLE, _process: HANDLE, _pid: u32) {}
}

/// The switches of [`Job::spawn`] for this crate's unit tests only, per
/// thread; no configuration and no command line reaches them (they do not
/// exist outside `cfg(test)`).
#[cfg(test)]
pub(crate) mod seam {
    use std::cell::{Cell, RefCell};

    use windows_sys::Win32::Foundation::HANDLE;

    /// Called after the child's creation, before anything else (the
    /// fallback's assign, the membership check, the resume), with the job,
    /// the child's process handle and its pid.
    pub type AfterCreate = Box<dyn Fn(HANDLE, HANDLE, u32)>;

    thread_local! {
        static FORCE_FALLBACK: Cell<bool> = const { Cell::new(false) };
        static OMIT_JOB_LIST: Cell<bool> = const { Cell::new(false) };
        static AFTER_CREATE: RefCell<Option<AfterCreate>> = const { RefCell::new(None) };
    }

    /// Take the fallback (create suspended, then assign) as if the job list
    /// had been refused.
    pub fn set_force_fallback(on: bool) {
        FORCE_FALLBACK.with(|f| f.set(on));
    }

    pub fn force_fallback() -> bool {
        FORCE_FALLBACK.with(Cell::get)
    }

    /// Create without the job list and without the fallback's assign: a
    /// child outside its job, for the membership check.
    pub fn set_omit_job_list(on: bool) {
        OMIT_JOB_LIST.with(|f| f.set(on));
    }

    pub fn omit_job_list() -> bool {
        OMIT_JOB_LIST.with(Cell::get)
    }

    pub fn set_after_create(hook: Option<AfterCreate>) {
        AFTER_CREATE.with(|h| *h.borrow_mut() = hook);
    }

    pub fn after_create(job: HANDLE, process: HANDLE, pid: u32) {
        AFTER_CREATE.with(|h| {
            if let Some(hook) = h.borrow().as_ref() {
                hook(job, process, pid);
            }
        });
    }
}

impl Job {
    /// Whether process `pid` is in this job.
    pub fn contains(&self, pid: u32) -> Option<bool> {
        use windows_sys::Win32::System::JobObjects::IsProcessInJob;
        use windows_sys::Win32::System::Threading::PROCESS_QUERY_LIMITED_INFORMATION;
        // SAFETY: a query on a process handle opened and closed here.
        unsafe {
            let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if handle.is_null() {
                return None;
            }
            let mut result = 0;
            let ok = IsProcessInJob(handle, self.job, &mut result);
            CloseHandle(handle);
            (ok != 0).then_some(result != 0)
        }
    }
}

#[cfg(test)]
mod tests;
