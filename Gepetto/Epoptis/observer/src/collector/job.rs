//! A child process tree in a Windows Job Object (BL-192 AP-5).
//!
//! The child is created suspended, assigned to the job and only then resumed,
//! so no thread of it runs, and no descendant can start, before the job holds
//! it; every descendant it starts is in the job too, unless a packaged (MSIX)
//! program among them starts children outside its package, which leave every
//! job. The job is `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`: when its only handle
//! closes, which the kernel does when the Observer dies however it dies, every
//! process in it ends. [`Job::terminate`] ends them explicitly (deadline,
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
    CloseHandle, HANDLE, HANDLE_FLAG_INHERIT, SetHandleInformation, WAIT_OBJECT_0,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
    QueryInformationJobObject, SetInformationJobObject, TerminateJobObject,
};
use windows_sys::Win32::System::Threading::{
    CREATE_NEW_PROCESS_GROUP, CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT, CreateProcessW,
    DeleteProcThreadAttributeList, EXTENDED_STARTUPINFO_PRESENT, GetExitCodeProcess,
    InitializeProcThreadAttributeList, LPPROC_THREAD_ATTRIBUTE_LIST, OpenProcess,
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST, PROCESS_INFORMATION, PROCESS_TERMINATE, ResumeThread,
    STARTF_USESTDHANDLES, STARTUPINFOEXW, TerminateProcess, UpdateProcThreadAttribute,
    WaitForSingleObject,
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
        let stdin = File::open("NUL")?;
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

        let mut size = 0usize;
        // SAFETY: the documented size query (null list) for one attribute.
        unsafe { InitializeProcThreadAttributeList(null_mut(), 1, 0, &mut size) };
        let mut list_storage = vec![0u8; size];
        let list: LPPROC_THREAD_ATTRIBUTE_LIST = list_storage.as_mut_ptr().cast();
        // SAFETY: `list` points to `size` writable bytes.
        if unsafe { InitializeProcThreadAttributeList(list, 1, 0, &mut size) } == 0 {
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
                    handles.as_ptr().cast::<c_void>(),
                    size_of_val(&handles),
                    null_mut(),
                    null(),
                ) == 0
                {
                    return Err(io::Error::last_os_error());
                }
            }
            // SAFETY: an all-zero STARTUPINFOEXW is valid before the fields are set.
            let mut startup: STARTUPINFOEXW = unsafe { std::mem::zeroed() };
            startup.StartupInfo.cb = size_of::<STARTUPINFOEXW>() as u32;
            startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
            startup.StartupInfo.hStdInput = handles[0];
            startup.StartupInfo.hStdOutput = handles[1];
            startup.StartupInfo.hStdError = handles[2];
            startup.lpAttributeList = list;
            let mut command = wide(OsStr::new(command_line));
            let block = environment_block(environment);
            let directory = wide(cwd.as_os_str());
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
            // The process is suspended: no thread of it has run, so it cannot
            // have started a descendant yet. Into the job, then run.
            // SAFETY: valid handles from CreateProcessW and this job.
            unsafe {
                if AssignProcessToJobObject(job.job, info.hProcess) == 0 {
                    let error = io::Error::last_os_error();
                    TerminateProcess(info.hProcess, 1);
                    CloseHandle(info.hThread);
                    CloseHandle(info.hProcess);
                    return Err(error);
                }
                ResumeThread(info.hThread);
                CloseHandle(info.hThread);
            }
            Ok((info.hProcess, info.dwProcessId))
        })();
        // SAFETY: `list` was initialized above and is not used after this.
        unsafe { DeleteProcThreadAttributeList(list) };
        let (process, pid) = result?;
        job.process = process;
        job.pid = pid;
        Ok(job)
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
