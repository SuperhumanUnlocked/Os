//! One bounded child process: its tree in its own [`Job`], both output streams
//! drained at the same time into bounded buffers, and one deadline for the
//! exit and both ends. Neither a full pipe nor a descendant that keeps one
//! open can hold the call. Git and the analysis adapters run through it, each
//! with its own command line, environment and limits.

use std::fs::File;
use std::io::{PipeReader, Read as _, Write as _};
use std::os::windows::io::OwnedHandle;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, channel};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use crate::collector::job::{Job, JobUsage};

/// How long an ended process tree gets to release its pipes.
const CLEANUP: Duration = Duration::from_secs(5);
/// How long a set cancellation can go unseen.
const POLL: Duration = Duration::from_millis(50);

/// What one process tree may take.
#[derive(Debug, Clone, Copy)]
pub(super) struct Bounds {
    /// For its exit and the end of both streams together.
    pub deadline: Duration,
    pub stdout: u64,
    pub stderr: u64,
}

/// Why a run gave no whole output.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Broken {
    Cancelled,
    Deadline,
    /// A stream is longer than its bound.
    Overflow,
    /// It could not be started, watched or read.
    Failed,
}

#[derive(Debug, PartialEq, Eq)]
pub(super) struct Finished {
    pub code: u32,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
}

/// A run and what its whole tree took, however it ended.
pub(super) struct Run {
    pub outcome: Result<Finished, Broken>,
    pub usage: JobUsage,
    pub wall: Duration,
}

/// How one stream ended.
enum Drained {
    Whole(Vec<u8>),
    Over,
    Failed,
}

/// Run `line` in `cwd` with exactly `environment` and `input` as its stdin
/// (NUL when that is empty). When it breaks a bound,
/// cannot be read or `cancelled` is set, the tree is ended before this
/// returns and its output is discarded.
pub(super) fn run(
    line: &str,
    cwd: &Path,
    environment: &[(String, String)],
    input: &[u8],
    bounds: Bounds,
    cancelled: Option<&AtomicBool>,
) -> Run {
    let started = Instant::now();
    let mut usage = JobUsage::default();
    let outcome = start(line, cwd, environment, input, bounds)
        .map_err(|_| Broken::Failed)
        .and_then(|(mut job, threads, streams)| {
            let outcome = supervise(&job, &streams, started + bounds.deadline, cancelled);
            if outcome.is_err() {
                job.terminate();
                job.wait(CLEANUP);
            }
            usage = job.usage();
            join(threads);
            outcome
        });
    Run {
        outcome,
        usage,
        wall: started.elapsed(),
    }
}

type Streams = Receiver<(usize, Drained)>;

fn start(
    line: &str,
    cwd: &Path,
    environment: &[(String, String)],
    input: &[u8],
    bounds: Bounds,
) -> std::io::Result<(Job, Vec<JoinHandle<()>>, Streams)> {
    let (stdout, stdout_writer) = std::io::pipe()?;
    let (stderr, stderr_writer) = std::io::pipe()?;
    let mut threads = Vec::new();
    let job = {
        let stdout_writer = File::from(OwnedHandle::from(stdout_writer));
        let stderr_writer = File::from(OwnedHandle::from(stderr_writer));
        // The parent's writers close with this block: only the tree has any.
        if input.is_empty() {
            Job::spawn(line, cwd, environment, &stdout_writer, &stderr_writer)?
        } else {
            let (stdin, mut feed) = std::io::pipe()?;
            let stdin = File::from(OwnedHandle::from(stdin));
            let job = Job::spawn_reading(
                line,
                cwd,
                environment,
                &stdin,
                &stdout_writer,
                &stderr_writer,
            )?;
            let input = input.to_vec();
            threads.push(std::thread::spawn(move || {
                // One that ends without reading it all shows in its answer.
                let _ = feed.write_all(&input);
            }));
            job
        }
    };
    let (sender, streams) = channel();
    let readers = [(stdout, bounds.stdout), (stderr, bounds.stderr)]
        .into_iter()
        .enumerate();
    threads.extend(readers.map(|(stream, (pipe, limit))| {
        let sender = sender.clone();
        std::thread::spawn(move || {
            // The supervisor may have given up on this stream already.
            let _ = sender.send((stream, drain(&pipe, limit)));
        })
    }));
    Ok((job, threads, streams))
}

/// With the tree gone the pipes have ended. A thread that still waits (a
/// process that left the job holds its pipe) is left behind, not joined.
fn join(threads: Vec<JoinHandle<()>>) {
    let patience = Instant::now() + CLEANUP;
    for thread in threads {
        while !thread.is_finished() && Instant::now() < patience {
            std::thread::sleep(Duration::from_millis(5));
        }
        if thread.is_finished() {
            let _ = thread.join();
        }
    }
}

fn drain(pipe: &PipeReader, limit: u64) -> Drained {
    let mut bytes = Vec::new();
    match pipe.take(limit + 1).read_to_end(&mut bytes) {
        Err(_) => Drained::Failed,
        Ok(_) if bytes.len() as u64 > limit => Drained::Over,
        Ok(_) => Drained::Whole(bytes),
    }
}

fn supervise(
    job: &Job,
    streams: &Streams,
    end: Instant,
    cancelled: Option<&AtomicBool>,
) -> Result<Finished, Broken> {
    // The next slice to wait for, while there is time and nobody cancelled.
    let slice = || {
        if cancelled.is_some_and(|flag| flag.load(Ordering::SeqCst)) {
            return Err(Broken::Cancelled);
        }
        let left = end.saturating_duration_since(Instant::now());
        if left.is_zero() {
            Err(Broken::Deadline)
        } else {
            Ok(left.min(POLL))
        }
    };
    let mut output = [Vec::new(), Vec::new()];
    let mut open = output.len();
    while open > 0 {
        match streams.recv_timeout(slice()?) {
            Ok((stream, Drained::Whole(bytes))) => {
                output[stream] = bytes;
                open -= 1;
            }
            Ok((_, Drained::Over)) => return Err(Broken::Overflow),
            Ok((_, Drained::Failed)) | Err(RecvTimeoutError::Disconnected) => {
                return Err(Broken::Failed);
            }
            Err(RecvTimeoutError::Timeout) => {}
        }
    }
    let code = loop {
        if let Some(code) = job.wait(slice()?) {
            break code;
        }
    };
    let [stdout, stderr] = output;
    Ok(Finished {
        code,
        stdout,
        stderr,
    })
}
