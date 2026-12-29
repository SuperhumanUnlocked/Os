//! Committed objects through a contained Git.
//!
//! One Git process at a time, in its own `Job`, started from the trusted
//! absolute executable in the approved main worktree with fixed arguments and
//! exactly the environment of [`environment`]: nothing ambient can redirect it
//! to another repository, index, configuration or object store, it takes no
//! optional lock and fetches nothing. Both output streams are drained at the
//! same time into bounded buffers, and exit and drain share one deadline, so
//! neither a full pipe nor a descendant that keeps one open can hold the call.
//! Output of a call that broke a limit or could not be read is discarded.

use std::fs::File;
use std::io::{PipeReader, Read as _};
use std::os::windows::io::OwnedHandle;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, channel};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use super::classify::HEADER_BYTES;
use super::contract::{GapCode, Oid, Target};
use super::evidence::blob_id;
use super::{ScanContext, physical};
use crate::change::RootKey;
use crate::collector::job::Job;

/// What one Git process may take.
#[derive(Debug, Clone, Copy)]
pub(super) struct Limits {
    /// For its exit and the end of both streams together.
    pub deadline: Duration,
    /// Per stream.
    pub bytes: u64,
}

impl Limits {
    pub const RULED: Self = Self {
        deadline: Duration::from_secs(60),
        bytes: 8 << 20,
    };
}

/// How long an ended process tree gets to release its pipes.
const CLEANUP: Duration = Duration::from_secs(5);

/// A gap without its target.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct Fault {
    pub code: GapCode,
    pub path: Option<String>,
}

impl Fault {
    pub fn whole(code: GapCode) -> Self {
        Self { code, path: None }
    }

    pub fn at(code: GapCode, path: &str) -> Self {
        Self {
            code,
            path: Some(path.into()),
        }
    }
}

/// One path of a commit's complete tree.
#[derive(Debug, Clone)]
pub(super) struct Entry {
    pub path: String,
    /// Git's octal spelling.
    pub mode: String,
    /// The object type is `blob` (a submodule's is `commit`).
    pub blob: bool,
    pub oid: Oid,
    /// 0 for what is no blob.
    pub size: u64,
    /// The first bytes, where only they can classify the file.
    pub header: Option<Vec<u8>>,
}

impl Entry {
    pub fn is_link(&self) -> bool {
        self.mode == "120000"
    }

    pub fn is_file(&self) -> bool {
        self.blob && self.mode.starts_with("100")
    }
}

pub(super) struct Git<'a> {
    context: &'a ScanContext,
    /// Every argument line, for the tests that count reads.
    #[cfg(test)]
    pub calls: std::cell::RefCell<Vec<String>>,
}

impl<'a> Git<'a> {
    pub fn new(context: &'a ScanContext) -> Self {
        Self {
            context,
            #[cfg(test)]
            calls: Default::default(),
        }
    }

    /// Run Git to its end; its exit code and stdout.
    fn run(&self, arguments: &str) -> Result<(u32, Vec<u8>), Fault> {
        #[cfg(test)]
        self.calls.borrow_mut().push(arguments.to_string());
        execute(
            &format!("\"{}\" {arguments}", self.context.git_exe),
            &self.context.repo_root,
            self.context.limits,
        )
        .map_err(Fault::whole)
    }

    /// Run Git; stdout of exit 0, `refused` for any other exit.
    fn output(&self, arguments: &str, refused: GapCode) -> Result<Vec<u8>, Fault> {
        match self.run(arguments)? {
            (0, stdout) => Ok(stdout),
            _ => Err(Fault::whole(refused)),
        }
    }

    /// The configured directory is the top of a main worktree: its Git and
    /// common directories are both its own `.git`.
    pub fn verify_main(&self) -> Result<(), Fault> {
        let invalid = GapCode::RootInvalid;
        let output = self.output(
            "rev-parse --show-toplevel --absolute-git-dir --path-format=absolute --git-common-dir",
            invalid,
        )?;
        let text = String::from_utf8(output).map_err(|_| Fault::whole(GapCode::ReadFailed))?;
        let found: Vec<String> = text.lines().map(|line| physical(Path::new(line))).collect();
        let root = physical(&self.context.repo_root);
        let own = physical(&self.context.repo_root.join(".git"));
        if found == [root, own.clone(), own] {
            Ok(())
        } else {
            Err(Fault::whole(invalid))
        }
    }

    /// Pin `target` once: its commit and the name it was read from.
    /// `configured` is the environment's root.
    pub fn resolve_ref(
        &self,
        target: Target,
        configured: Option<&Path>,
    ) -> Result<(Oid, &'static str), Fault> {
        const HEAD: &str = "HEAD";
        const ORIGIN: &str = "refs/remotes/origin/master";
        match (target, configured) {
            (Target::OriginMaster, _) => Ok((self.commit_of(ORIGIN)?, ORIGIN)),
            (Target::Environment(RootKey::Lane1), Some(root)) => {
                if physical(root) != physical(&self.context.repo_root) {
                    return Err(Fault::whole(GapCode::RootInvalid));
                }
                Ok((self.commit_of(HEAD)?, HEAD))
            }
            (Target::Environment(RootKey::Lane2), Some(root)) => {
                Ok((self.worktree_head(root)?, HEAD))
            }
            // Bound by an owner's evidence, never by a reference.
            _ => Err(Fault::whole(GapCode::CaptureMissing)),
        }
    }

    fn commit_of(&self, name: &str) -> Result<Oid, Fault> {
        let unavailable = GapCode::RefUnavailable;
        let output = self.output(
            &format!("rev-parse --verify --end-of-options {name}^{{commit}}"),
            unavailable,
        )?;
        one_oid(&output).ok_or(Fault::whole(unavailable))
    }

    /// The `HEAD` of the one linked worktree registered at `root`.
    fn worktree_head(&self, root: &Path) -> Result<Oid, Fault> {
        let output = self.output("worktree list --porcelain -z", GapCode::ReadFailed)?;
        let wanted = physical(root);
        if wanted == physical(&self.context.repo_root) {
            return Err(Fault::whole(GapCode::RootInvalid));
        }
        // A record is its attributes, each ended by NUL, and one more NUL.
        let attributes: Vec<&[u8]> = output.split(|byte| *byte == 0).collect();
        let mut matches = attributes
            .split(|attribute| attribute.is_empty())
            .filter(|record| {
                record
                    .first()
                    .and_then(|first| first.strip_prefix(b"worktree "))
                    .and_then(|path| std::str::from_utf8(path).ok())
                    .is_some_and(|path| physical(Path::new(path)) == wanted)
            });
        let (Some(record), None) = (matches.next(), matches.next()) else {
            return Err(Fault::whole(GapCode::RootInvalid));
        };
        let unusable = |attribute: &&[u8]| {
            *attribute == b"bare"
                || *attribute == b"prunable"
                || attribute.starts_with(b"prunable ")
        };
        if record.iter().any(unusable) {
            return Err(Fault::whole(GapCode::RootInvalid));
        }
        record
            .iter()
            .find_map(|attribute| attribute.strip_prefix(b"HEAD "))
            .and_then(one_oid)
            // The null id: a worktree whose branch has no commit yet.
            .filter(|oid| oid.as_str().bytes().any(|b| b != b'0'))
            .ok_or(Fault::whole(GapCode::RefUnavailable))
    }

    /// The tree of `commit`, once it is known to be a commit.
    pub fn tree(&self, commit: &Oid) -> Result<Oid, Fault> {
        let unavailable = GapCode::CommitUnavailable;
        let kind = self.output(&format!("cat-file -t {}", commit.as_str()), unavailable)?;
        if kind.trim_ascii_end() != b"commit" {
            return Err(Fault::whole(unavailable));
        }
        let output = self.output(
            &format!(
                "rev-parse --verify --end-of-options {}^{{tree}}",
                commit.as_str()
            ),
            GapCode::ReadFailed,
        )?;
        one_oid(&output).ok_or(Fault::whole(GapCode::ReadFailed))
    }

    /// Every path of `commit`.
    pub fn entries(&self, commit: &Oid) -> Result<Vec<Entry>, Fault> {
        let output = self.output(
            &format!("ls-tree -r -l -z --full-tree {}", commit.as_str()),
            GapCode::ReadFailed,
        )?;
        parse_tree(&output).ok_or(Fault::whole(GapCode::ReadFailed))
    }

    /// The first [`HEADER_BYTES`] of the file `entry`.
    pub fn header(&self, entry: &Entry) -> Result<Vec<u8>, Fault> {
        let mut bytes = self
            .read_blob(&entry.oid, entry.size)
            .map_err(|code| Fault::at(code, &entry.path))?;
        bytes.truncate(HEADER_BYTES);
        Ok(bytes)
    }

    /// The whole blob `oid` as committed (no conversion): of the type, the
    /// length and the identity asked for, and at most the byte limit.
    pub fn read_blob(&self, oid: &Oid, size: u64) -> Result<Vec<u8>, GapCode> {
        if size > self.context.limits.bytes {
            return Err(GapCode::Limit);
        }
        let bytes = self
            .output(
                &format!("cat-file blob {}", oid.as_str()),
                GapCode::ReadFailed,
            )
            .map_err(|fault| fault.code)?;
        if bytes.len() as u64 != size || blob_id(&bytes).as_ref() != Some(oid) {
            return Err(GapCode::ReadFailed);
        }
        Ok(bytes)
    }
}

/// The object id that is all of `output`, up to one line end.
fn one_oid(output: &[u8]) -> Option<Oid> {
    let line = output.strip_suffix(b"\n").unwrap_or(output);
    Oid::parse(std::str::from_utf8(line).ok()?)
}

/// `ls-tree -r -l -z`: `<mode> <type> <oid> <size>\t<path>\0` each. `None`
/// when any entry is not exactly that (a missing blob has no size), its path
/// cannot be represented or repeats.
fn parse_tree(output: &[u8]) -> Option<Vec<Entry>> {
    let mut entries = Vec::new();
    if output.is_empty() {
        return Some(entries);
    }
    for record in output.strip_suffix(b"\0")?.split(|byte| *byte == 0) {
        let tab = record.iter().position(|byte| *byte == b'\t')?;
        let facts = std::str::from_utf8(&record[..tab]).ok()?;
        let path = std::str::from_utf8(&record[tab + 1..]).ok()?;
        let facts: Vec<&str> = facts.split_ascii_whitespace().collect();
        let [mode, kind, oid, size] = facts[..] else {
            return None;
        };
        if path.split('/').any(|part| matches!(part, "" | "." | "..")) {
            return None;
        }
        let blob = kind == "blob";
        entries.push(Entry {
            path: path.into(),
            mode: mode.into(),
            blob,
            oid: Oid::parse(oid)?,
            size: if blob { size.parse().ok()? } else { 0 },
            header: None,
        });
    }
    let mut paths: Vec<&str> = entries.iter().map(|entry| entry.path.as_str()).collect();
    paths.sort_unstable();
    let repeated = paths.windows(2).any(|pair| pair[0] == pair[1]);
    (!repeated).then_some(entries)
}

/// Everything Git gets: no ambient `GIT_*`, no system or user configuration.
fn environment() -> Vec<(String, String)> {
    let system = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let mut out = vec![("SystemRoot".to_string(), system)];
    for (name, value) in [
        ("GIT_ATTR_NOSYSTEM", "1"),
        ("GIT_CONFIG_GLOBAL", "NUL"),
        ("GIT_CONFIG_NOSYSTEM", "1"),
        ("GIT_NO_LAZY_FETCH", "1"),
        ("GIT_NO_REPLACE_OBJECTS", "1"),
        ("GIT_OPTIONAL_LOCKS", "0"),
        ("GIT_TERMINAL_PROMPT", "0"),
        ("LC_ALL", "C"),
    ] {
        out.push((name.into(), value.into()));
    }
    out
}

/// How one stream ended.
enum Drained {
    Whole(Vec<u8>),
    Over,
    Failed,
}

/// Run `line` to its exit and the end of both streams; its exit code and
/// stdout. `LIMIT` for a stream over its bytes or a passed deadline,
/// `READ_FAILED` for everything else that keeps the output from being whole.
/// On either, the process tree is ended before this returns.
pub(super) fn execute(line: &str, cwd: &Path, limits: Limits) -> Result<(u32, Vec<u8>), GapCode> {
    let end = Instant::now() + limits.deadline;
    let failed = |_: std::io::Error| GapCode::ReadFailed;
    let (stdout, stdout_writer) = std::io::pipe().map_err(failed)?;
    let (stderr, stderr_writer) = std::io::pipe().map_err(failed)?;
    let mut job = {
        let stdout_writer = File::from(OwnedHandle::from(stdout_writer));
        let stderr_writer = File::from(OwnedHandle::from(stderr_writer));
        // The parent's writers close with this block: only the tree has any.
        Job::spawn(line, cwd, &environment(), &stdout_writer, &stderr_writer).map_err(failed)?
    };
    let (sender, receiver) = channel();
    let readers: Vec<JoinHandle<()>> = [stdout, stderr]
        .into_iter()
        .enumerate()
        .map(|(stream, pipe)| {
            let sender = sender.clone();
            std::thread::spawn(move || {
                // The supervisor may have given up on this stream already.
                let _ = sender.send((stream, drain(&pipe, limits.bytes)));
            })
        })
        .collect();
    let outcome = supervise(&job, &receiver, end);
    if outcome.is_err() {
        job.terminate();
        job.wait(CLEANUP);
    }
    // With the tree gone the pipes have ended. A reader that still waits (a
    // process that left the job holds its pipe) is left behind, not joined.
    let patience = Instant::now() + CLEANUP;
    for reader in readers {
        while !reader.is_finished() && Instant::now() < patience {
            std::thread::sleep(Duration::from_millis(5));
        }
        if reader.is_finished() {
            let _ = reader.join();
        }
    }
    outcome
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
    streams: &Receiver<(usize, Drained)>,
    end: Instant,
) -> Result<(u32, Vec<u8>), GapCode> {
    let left = || end.saturating_duration_since(Instant::now());
    let mut stdout = Vec::new();
    for _ in 0..2 {
        match streams.recv_timeout(left()) {
            Ok((0, Drained::Whole(bytes))) => stdout = bytes,
            Ok((_, Drained::Whole(_))) => {}
            Ok((_, Drained::Over)) | Err(RecvTimeoutError::Timeout) => return Err(GapCode::Limit),
            Ok((_, Drained::Failed)) | Err(RecvTimeoutError::Disconnected) => {
                return Err(GapCode::ReadFailed);
            }
        }
    }
    let code = job.wait(left()).ok_or(GapCode::Limit)?;
    Ok((code, stdout))
}
