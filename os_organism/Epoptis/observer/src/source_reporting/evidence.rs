//! Owner evidence: what the release owner and the DevInfra owner said, as
//! captured by the caller.
//!
//! A capture is a file with the owner's original output and the facts that
//! were true around the call. Everything here is a pure check of its bytes: no
//! owner tool is started, no release or export is opened and no path of a
//! capture is touched, so an old capture is judged as it was on its day.
//! Paths are therefore compared by their spelling (case and separators aside).
//!
//! `CAPTURE_INVALID`: the capture is not the closed v1 form, breaks a rule for
//! one of its values, or does not show an active release. `EXPORT_INVALID`: a
//! well-formed export capture whose facts do not agree.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::fs::File;
use std::io::Read as _;
use std::path::{Path, PathBuf};

use serde::de::{Error as _, MapAccess, Visitor};
use serde::{Deserialize, Deserializer};
use windows_sys::Win32::Security::Cryptography::{
    BCRYPT_ALG_HANDLE, BCRYPT_SHA1_ALG_HANDLE, BCRYPT_SHA256_ALG_HANDLE, BCryptHash,
};

use super::classify::{HEADER_BYTES, needs_header};
use super::contract::{Digest, GapCode, MAX_INPUT_BYTES, Object, Oid, Scope, Target};
use super::git::Entry;
use crate::config::{normalize, root_path};
use crate::timestamp::Timestamp;

const CAPTURE_VERSION: u32 = 1;
const MARKER_VERSION: u32 = 1;
/// Where the exports lie in the Product's common Git directory.
const EXPORT_STORE: &str = "gepetto-devinfra";
/// The object id of the empty file.
const EMPTY_BLOB: &str = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391";

/// What pins a target before its tree is read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct Pin {
    pub commit: Oid,
    pub reference: String,
    pub export_identity: Option<Digest>,
    pub observed_at: Option<Timestamp>,
    pub tag: Option<String>,
}

/// One capture file's bytes and their digest.
pub(super) struct Capture {
    bytes: Vec<u8>,
    digest: Digest,
}

impl Capture {
    /// The capture among `files`, all given for one target: exactly one.
    pub fn read(files: &[PathBuf]) -> Result<Self, GapCode> {
        let file = match files {
            [] => return Err(GapCode::CaptureMissing),
            [file] => file,
            _ => return Err(GapCode::CaptureInvalid),
        };
        let mut bytes = Vec::new();
        File::open(file)
            .and_then(|file| file.take(MAX_INPUT_BYTES + 1).read_to_end(&mut bytes))
            .map_err(|error| match error.kind() {
                std::io::ErrorKind::NotFound => GapCode::CaptureMissing,
                _ => GapCode::ReadFailed,
            })?;
        Self::of(bytes)
    }

    pub fn of(bytes: Vec<u8>) -> Result<Self, GapCode> {
        if bytes.len() as u64 > MAX_INPUT_BYTES {
            return Err(GapCode::Limit);
        }
        let digest = sha256(&bytes).ok_or(GapCode::ReadFailed)?;
        Ok(Self { bytes, digest })
    }
}

/// SHA-256 by the platform; `None` when it fails or the input is too long for
/// one call.
pub(super) fn sha256(bytes: &[u8]) -> Option<Digest> {
    hash(BCRYPT_SHA256_ALG_HANDLE, bytes).map(Digest::of)
}

/// The id Git gives a blob of `bytes`; `None` as for [`sha256`].
pub(super) fn blob_id(bytes: &[u8]) -> Option<Oid> {
    let mut object = format!("blob {}\0", bytes.len()).into_bytes();
    object.extend_from_slice(bytes);
    let id: [u8; 20] = hash(BCRYPT_SHA1_ALG_HANDLE, &object)?;
    let hex: String = id.iter().map(|byte| format!("{byte:02x}")).collect();
    Oid::parse(&hex)
}

/// One call of the platform's hash `algorithm`, whose result has `N` bytes.
fn hash<const N: usize>(algorithm: BCRYPT_ALG_HANDLE, bytes: &[u8]) -> Option<[u8; N]> {
    let length = u32::try_from(bytes.len()).ok()?;
    let mut hash = [0_u8; N];
    // SAFETY: the algorithm is a constant pseudo-handle, no secret is passed
    // (null, 0), and both buffers are valid for exactly the lengths given.
    let status = unsafe {
        BCryptHash(
            algorithm,
            std::ptr::null(),
            0,
            bytes.as_ptr(),
            length,
            hash.as_mut_ptr(),
            hash.len() as u32,
        )
    };
    (status == 0).then_some(hash)
}

/// The owner's process: its exit code and its stdout as written.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Call {
    exit: i64,
    stdout: String,
}

/// An absolute path, held as its identity.
#[derive(PartialEq, Eq)]
struct Place(String);

impl<'de> Deserialize<'de> for Place {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        root_path(&String::deserialize(deserializer)?)
            .map(|(identity, _)| Self(identity))
            .ok_or_else(|| D::Error::custom("not an absolute path"))
    }
}

fn closed<'de, T: Deserialize<'de>>(bytes: &'de [u8]) -> Result<T, GapCode> {
    serde_json::from_slice::<Object<T>>(bytes)
        .map(|Object(value)| value)
        .map_err(|_| GapCode::CaptureInvalid)
}

fn require(holds: bool, otherwise: GapCode) -> Result<(), GapCode> {
    if holds { Ok(()) } else { Err(otherwise) }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReleaseCapture {
    v: u32,
    target: Target,
    observed_at: Timestamp,
    call: Object<Call>,
    current: Place,
    before: Place,
    after: Place,
}

/// The release that was active at the configured production root, by the
/// release owner's own answer.
pub(super) fn bind_release(capture: &Capture, configured: &Path) -> Result<Pin, GapCode> {
    let invalid = GapCode::CaptureInvalid;
    let read: ReleaseCapture = closed(&capture.bytes)?;
    let Object(call) = read.call;
    let production = Target::Environment(crate::change::RootKey::Production);
    require(
        read.v == CAPTURE_VERSION && read.target == production && call.exit == 0,
        invalid,
    )?;
    let release = release_line(&call.stdout).ok_or(invalid)?;
    // The pointer named the reported release before and after the answer.
    require(
        read.current.0 == normalize(&configured.to_string_lossy())
            && read.before == release.root
            && read.after == release.root,
        invalid,
    )?;
    Ok(Pin {
        commit: release.commit,
        reference: capture.digest.as_str().into(),
        export_identity: None,
        observed_at: Some(read.observed_at),
        tag: Some(release.tag),
    })
}

struct Release {
    tag: String,
    commit: Oid,
    root: Place,
}

/// The one line `persistence release-identity` prints for an active release:
/// these fields in this order, whole, with at most one line end. A development
/// checkout, an inactive release and a rehearsal print something else.
fn release_line(stdout: &str) -> Option<Release> {
    let line = stdout
        .strip_suffix("\r\n")
        .or_else(|| stdout.strip_suffix('\n'))
        .unwrap_or(stdout);
    if line.contains(['\r', '\n']) {
        return None;
    }
    let fields: Vec<&str> = line.split(" | ").collect();
    let [
        "release",
        "OK",
        tag,
        commit,
        "rehearsal=False",
        root,
        "production=True",
    ] = fields[..]
    else {
        return None;
    };
    let (root, _) = root_path(root.strip_prefix("root=")?)?;
    Some(Release {
        tag: tag
            .strip_prefix("tag=")
            .filter(|tag| !tag.is_empty())?
            .into(),
        commit: Oid::parse(commit.strip_prefix("commit=")?)?,
        root: Place(root),
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ExportCapture {
    v: u32,
    target: Target,
    observed_at: Timestamp,
    call: Object<Call>,
    repo_root: Place,
    executing_export: Place,
    require_run: bool,
    marker: Object<Marker>,
    headers: Headers,
}

/// The export's own `.gepetto-export.json`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Marker {
    schema_version: u32,
    revision: Oid,
    tree: Oid,
    files: Vec<(String, String, Oid, String)>,
    identity: Digest,
}

/// The stdout of `revisions.py resolve`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Resolved {
    binding: Object<OwnerBinding>,
    export: Place,
    /// No binary is asked for, so none is named.
    #[serde(rename = "binaries")]
    _binaries: Object<Nothing>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerBinding {
    #[serde(rename = "source_root")]
    _source_root: Place,
    revision: Oid,
    export_identity: Digest,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Nothing {}

/// The first bytes of each file its name cannot classify. A repeated path is
/// refused before it is held, however it is escaped.
struct Headers(BTreeMap<String, Vec<u8>>);

impl<'de> Deserialize<'de> for Headers {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct ByPath;
        impl<'de> Visitor<'de> for ByPath {
            type Value = Headers;

            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("an object of byte arrays")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Headers, A::Error> {
                let mut headers = BTreeMap::new();
                while let Some(path) = map.next_key::<String>()? {
                    if headers.contains_key(&path) {
                        return Err(A::Error::custom("a repeated path"));
                    }
                    let bytes: Vec<u8> = map.next_value()?;
                    if !(1..=HEADER_BYTES).contains(&bytes.len()) {
                        return Err(A::Error::custom("a header has 1 to 128 bytes"));
                    }
                    headers.insert(path, bytes);
                }
                Ok(Headers(headers))
            }
        }
        deserializer.deserialize_map(ByPath)
    }
}

/// The verified export the DevInfra owner selected in `scope`: its pin, its
/// tree id and its files. `repo_root` are the spellings of the Product's main
/// worktree, `common` is its common Git directory.
pub(super) fn bind_export(
    capture: &Capture,
    repo_root: &[String],
    common: &str,
    scope: Scope,
) -> Result<(Pin, Oid, Vec<Entry>), GapCode> {
    let read: ExportCapture = closed(&capture.bytes)?;
    let (Object(call), Object(marker)) = (read.call, read.marker);
    require(
        read.v == CAPTURE_VERSION
            && read.target == Target::Export
            && marker.schema_version == MARKER_VERSION,
        GapCode::CaptureInvalid,
    )?;
    let entries = entries(marker.files, read.headers).ok_or(GapCode::CaptureInvalid)?;

    let disagrees = GapCode::ExportInvalid;
    // A failed resolution has no answer to read.
    require(call.exit == 0, disagrees)?;
    let resolved: Resolved = closed(call.stdout.as_bytes())?;
    let Object(binding) = resolved.binding;
    let store = format!("{common}\\{EXPORT_STORE}\\{}", binding.revision.as_str());
    require(
        repo_root.contains(&read.repo_root.0)
            && read.require_run == (scope == Scope::Run)
            && resolved.export.0 == store
            && read.executing_export.0 == store
            && marker.revision == binding.revision
            && marker.identity == binding.export_identity,
        disagrees,
    )?;
    let pin = Pin {
        commit: binding.revision,
        reference: capture.digest.as_str().into(),
        export_identity: Some(binding.export_identity),
        observed_at: Some(read.observed_at),
        tag: None,
    };
    Ok((pin, marker.tree, entries))
}

/// The marker's files with their headers. `None` when a value or a path breaks
/// the export's rules, two paths are one on Windows, or `headers` does not
/// name exactly the files that need one.
fn entries(files: Vec<(String, String, Oid, String)>, headers: Headers) -> Option<Vec<Entry>> {
    let Headers(mut headers) = headers;
    let mut seen = BTreeSet::new();
    let mut entries = Vec::with_capacity(files.len());
    for (path, mode, oid, sha256) in files {
        let valid = matches!(mode.as_str(), "100644" | "100755")
            && Digest::parse(&format!("sha256:{sha256}")).is_some()
            && contained(&path)
            && seen.insert(path.to_lowercase());
        if !valid {
            return None;
        }
        let mut entry = Entry {
            path,
            mode,
            blob: true,
            // The marker has no sizes; only empty or not decides a rule.
            size: u64::from(oid.as_str() != EMPTY_BLOB),
            oid,
            header: None,
        };
        if needs_header(&entry) {
            entry.header = Some(headers.remove(&entry.path)?);
        }
        entries.push(entry);
    }
    headers.is_empty().then_some(entries)
}

/// A relative, slash-separated path that stays below the export on Windows.
pub(super) fn contained(path: &str) -> bool {
    !path.contains(['\\', ':', '\0'])
        && path
            .split('/')
            .all(|part| !matches!(part, "" | "." | "..") && !part.ends_with([' ', '.']))
}
