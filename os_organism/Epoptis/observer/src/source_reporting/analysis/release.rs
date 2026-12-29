//! The active release as a source: what the release owner verified, bound to
//! the request and to the pointer as it stands (BL-207 AP-3 §3).
//!
//! `Invoke-Observer.ps1 release-evidence` runs the owner's own checks
//! (`tools/release/release-common.ps1`: the pointer, the manifest reader and
//! the full integrity check) and states their answer in one document. Here it
//! is bound, not repeated: the pointer must still lead to that release, and
//! the sealed file list must still be the one the owner's tree digest names.
//! Every file is then read in place and compared with its sealed digest.

use std::path::{Path, PathBuf};

use serde::Deserialize;

use super::contract::{Gap, GapCode, Sealed, Stop};
use crate::config::normalize;
use crate::source_reporting::contract::{Digest, MAX_INPUT_BYTES, Object, Oid, Repository};
use crate::source_reporting::evidence::{contained, sha256};
use crate::source_reporting::physical;

const FILE_LIST: &str = "release.files.sha256";
/// Artifacts that the release build put into the tree, no delivered source.
const GENERATED: [&str; 2] = [
    "os_organism/Epoptis/observer/adapters/",
    "os_organism/Epoptis/observer/bin/",
];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Evidence {
    schema_version: u32,
    kind: String,
    repository: Repository,
    environment: String,
    /// The production pointer, as configured.
    current: String,
    /// Where it led: the release's own directory.
    root: String,
    tag: String,
    commit: Oid,
    tree_digest: Digest,
    state_root: String,
}

/// The release a request is about.
pub(super) struct Release {
    /// The configured pointer.
    current: PathBuf,
    /// The release's own directory, no link.
    pub root: PathBuf,
    pub commit: Oid,
    pub tree: Digest,
    pub state_root: PathBuf,
}

/// The release that `evidence` proves for the request's `sealed`, active at
/// the configured root `current`.
pub(super) fn bind(evidence: &[u8], sealed: &Sealed, current: &Path) -> Result<Release, Stop> {
    let mismatch = |why: &str| Err(Gap::new(GapCode::ManifestMismatch, why).into());
    let Object(read) = serde_json::from_slice::<Object<Evidence>>(evidence)
        .map_err(|error| Gap::new(GapCode::ManifestInvalid, error.to_string()))?;
    let state_root = PathBuf::from(&read.state_root);
    if read.schema_version != 1 || read.tag.is_empty() || !state_root.is_absolute() {
        return Err(Gap::new(
            GapCode::ManifestInvalid,
            "schema_version, tag or state_root",
        )
        .into());
    }
    if (
        read.kind.as_str(),
        read.repository,
        read.environment.as_str(),
    ) != ("release", Repository::Os, "production")
        || normalize(&read.current) != normalize(&current.to_string_lossy())
    {
        return mismatch("kind, repository, environment or pointer is not the bound one");
    }
    if read.commit != sealed.commit || read.tree_digest != sealed.candidate {
        return mismatch("commit or candidate differs from the request");
    }
    let release = Release {
        current: current.to_path_buf(),
        root: PathBuf::from(read.root),
        commit: read.commit,
        tree: read.tree_digest,
        state_root,
    };
    release.still_active()?;
    Ok(release)
}

impl Release {
    /// The pointer leads to this release and to no other.
    pub fn still_active(&self) -> Result<(), Stop> {
        if physical(&self.current) == normalize(&self.root.to_string_lossy()) {
            Ok(())
        } else {
            Err(Gap::new(
                GapCode::CandidateDrift,
                "the active release is not the one of the evidence",
            )
            .into())
        }
    }

    /// The sealed files, by path: only from the list the owner verified.
    pub fn files(&self) -> Result<Vec<(String, Digest)>, Stop> {
        use std::io::Read as _;
        let drift = |why: &str| -> Stop {
            Gap::new(GapCode::CandidateDrift, format!("{FILE_LIST}: {why}")).into()
        };
        let mut bytes = Vec::new();
        std::fs::File::open(self.root.join(FILE_LIST))
            .and_then(|file| file.take(MAX_INPUT_BYTES + 1).read_to_end(&mut bytes))
            .map_err(|error| drift(&error.to_string()))?;
        if sha256(&bytes).as_ref() != Some(&self.tree) {
            return Err(drift("not the list of the tree digest"));
        }
        let line = |line: &str| {
            let (digest, path) = line.split_once("  ")?;
            let digest = Digest::parse(&format!("sha256:{digest}"))?;
            contained(path).then(|| (path.to_string(), digest))
        };
        let text = String::from_utf8(bytes).map_err(|_| drift("no text"))?;
        text.lines()
            .map(|text| line(text).ok_or_else(|| drift("an unknown line")))
            .filter(|file| {
                let generated = |path: &str| GENERATED.iter().any(|own| path.starts_with(own));
                !file.as_ref().is_ok_and(|(path, _)| generated(path))
            })
            .collect()
    }
}
