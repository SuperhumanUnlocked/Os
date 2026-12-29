//! The closed v1 wire types: the request read from stdin and the snapshot
//! written to stdout. Struct fields are declared in the order of their wire
//! names, so every object's keys are sorted.

use std::collections::BTreeMap;
use std::fmt;
use std::io::Read;
use std::marker::PhantomData;

use serde::de::value::MapAccessDeserializer;
use serde::de::{Error as _, MapAccess, Visitor};
use serde::{Deserialize, Deserializer, Serialize, Serializer};

use super::classify::{Class, Domain, Label};
use super::evidence::Pin;
use super::git::Fault;
use crate::change::RootKey;
use crate::timestamp::Timestamp;

const SCHEMA_VERSION: u32 = 1;
/// The version of the rule table in `classify`.
pub(super) const RULES_VERSION: u32 = 1;
/// The largest request, machine file and capture that is read.
pub(super) const MAX_INPUT_BYTES: u64 = 8 << 20;

/// Declare a closed vocabulary: its wire spellings, ordered by them.
macro_rules! wire_enum {
    ($(#[$meta:meta])* $name:ident { $($(#[$note:meta])* $variant:ident = $text:literal,)+ }) => {
        $(#[$meta])*
        #[derive(Debug, Clone, Copy, PartialEq, Eq)]
        pub enum $name { $($(#[$note])* $variant,)+ }

        impl $name {
            pub fn as_str(self) -> &'static str {
                match self { $(Self::$variant => $text,)+ }
            }
        }

        impl Ord for $name {
            fn cmp(&self, other: &Self) -> std::cmp::Ordering {
                self.as_str().cmp(other.as_str())
            }
        }

        impl PartialOrd for $name {
            fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
                Some(self.cmp(other))
            }
        }

        impl serde::Serialize for $name {
            fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
                serializer.serialize_str(self.as_str())
            }
        }

        impl<'de> serde::Deserialize<'de> for $name {
            fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
                let text = <String as serde::Deserialize>::deserialize(deserializer)?;
                match text.as_str() {
                    $($text => Ok(Self::$variant),)+
                    _ => Err(serde::de::Error::custom("an unknown value")),
                }
            }
        }
    };
}
pub(super) use wire_enum;

/// Why a request is refused before any source is read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RequestError(String);

impl RequestError {
    pub fn new(detail: impl Into<String>) -> Self {
        Self(detail.into())
    }
}

impl fmt::Display for RequestError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "REQUEST_INVALID: {}", self.0)
    }
}

impl std::error::Error for RequestError {}

/// A JSON object read into the closed struct `T`. A derived struct alone also
/// accepts an array of its fields in order.
pub(super) struct Object<T>(pub T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct Only<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for Only<T> {
            type Value = Object<T>;

            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        deserializer.deserialize_any(Only(PhantomData))
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Repository {
    #[serde(rename = "Os")]
    Os,
    #[serde(rename = "Os-DevInfra")]
    OsDevInfra,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Scope {
    #[serde(rename = "committed")]
    Committed,
    #[serde(rename = "selected")]
    Selected,
    #[serde(rename = "run")]
    Run,
}

/// What a request can ask for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Target {
    Environment(RootKey),
    OriginMaster,
    Export,
}

impl Target {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Environment(key) => key.as_str(),
            Self::OriginMaster => "origin/master",
            Self::Export => "export",
        }
    }
}

impl<'de> Deserialize<'de> for Target {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        let text = String::deserialize(deserializer)?;
        match text.as_str() {
            "origin/master" => Ok(Self::OriginMaster),
            "export" => Ok(Self::Export),
            other => RootKey::parse(other)
                .map(Self::Environment)
                .ok_or_else(|| D::Error::custom("unknown target")),
        }
    }
}

/// A valid request: only [`Request::parse`] makes one.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Request {
    repository: Repository,
    scope: Scope,
    targets: Vec<Target>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WireRequest {
    schema_version: u32,
    repository: Repository,
    scope: Scope,
    targets: Vec<Target>,
}

impl Request {
    /// Read and parse one request of at most 8 MiB.
    pub fn read(input: impl Read) -> Result<Self, RequestError> {
        let mut bytes = Vec::new();
        input
            .take(MAX_INPUT_BYTES + 1)
            .read_to_end(&mut bytes)
            .map_err(|error| RequestError::new(format!("the request is unreadable: {error}")))?;
        Self::parse(&bytes)
    }

    pub fn parse(bytes: &[u8]) -> Result<Self, RequestError> {
        if bytes.len() as u64 > MAX_INPUT_BYTES {
            return Err(RequestError::new("the request is larger than 8 MiB"));
        }
        let Object(wire) = serde_json::from_slice::<Object<WireRequest>>(bytes)
            .map_err(|error| RequestError::new(error.to_string()))?;
        if wire.schema_version != SCHEMA_VERSION {
            return Err(RequestError::new("schema_version must be 1"));
        }
        let of_repository = |target: &Target| match wire.repository {
            Repository::Os => *target != Target::Export,
            Repository::OsDevInfra => *target == Target::Export,
        };
        let fits = match wire.repository {
            Repository::Os => wire.scope == Scope::Committed,
            Repository::OsDevInfra => wire.scope != Scope::Committed,
        };
        if !fits || !wire.targets.iter().all(of_repository) {
            return Err(RequestError::new(
                "the scope or a target does not belong to the repository",
            ));
        }
        let repeated = |(index, target): (usize, &Target)| wire.targets[..index].contains(target);
        if wire.targets.is_empty() || wire.targets.iter().enumerate().any(repeated) {
            return Err(RequestError::new("targets must be nonempty and unique"));
        }
        Ok(Self {
            repository: wire.repository,
            scope: wire.scope,
            targets: wire.targets,
        })
    }

    /// The request for the committed revision of the Product `target`.
    pub(super) fn committed(target: Target) -> Self {
        Self {
            repository: Repository::Os,
            scope: Scope::Committed,
            targets: vec![target],
        }
    }

    pub fn targets(&self) -> &[Target] {
        &self.targets
    }

    pub fn scope(&self) -> Scope {
        self.scope
    }
}

fn lower_hex(text: &str, length: usize) -> bool {
    text.len() == length
        && text
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// A Git object id: 40 lowercase hexadecimal characters.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(transparent)]
pub struct Oid(String);

impl Oid {
    pub fn parse(text: &str) -> Option<Self> {
        lower_hex(text, 40).then(|| Self(text.to_string()))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

impl<'de> Deserialize<'de> for Oid {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        Self::parse(&String::deserialize(deserializer)?)
            .ok_or_else(|| D::Error::custom("not an object id"))
    }
}

/// A SHA-256 digest: `sha256:` and 64 lowercase hexadecimal characters.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(transparent)]
pub struct Digest(String);

impl Digest {
    pub fn parse(text: &str) -> Option<Self> {
        text.strip_prefix("sha256:")
            .is_some_and(|hex| lower_hex(hex, 64))
            .then(|| Self(text.to_string()))
    }

    pub(super) fn of(hash: [u8; 32]) -> Self {
        let hex: String = hash.iter().map(|byte| format!("{byte:02x}")).collect();
        Self(format!("sha256:{hex}"))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

impl<'de> Deserialize<'de> for Digest {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        Self::parse(&String::deserialize(deserializer)?)
            .ok_or_else(|| D::Error::custom("not a SHA-256 digest"))
    }
}

wire_enum! {
    /// Why a target, or a path of it, is not established.
    GapCode {
        CaptureInvalid = "CAPTURE_INVALID",
        CaptureMissing = "CAPTURE_MISSING",
        CommitUnavailable = "COMMIT_UNAVAILABLE",
        ExportInvalid = "EXPORT_INVALID",
        /// The package layout is absent or ambiguous; the rows stay.
        Layout = "LAYOUT",
        Limit = "LIMIT",
        ReadFailed = "READ_FAILED",
        RefUnavailable = "REF_UNAVAILABLE",
        RootInvalid = "ROOT_INVALID",
        /// A symbolic link or submodule, listed and not followed; the rows stay.
        UnsupportedEntry = "UNSUPPORTED_ENTRY",
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Gap {
    pub code: GapCode,
    pub path: Option<String>,
    pub target: &'static str,
}

/// Where a target's revision comes from. `reference` is the Git name it was
/// read from, or the digest of the capture that proves it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Binding {
    pub commit: Oid,
    /// Of `export` only.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub export_identity: Option<Digest>,
    /// When the capture was taken; none without a capture.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub observed_at: Option<Timestamp>,
    #[serde(rename = "ref")]
    pub reference: String,
    /// Of `production` only.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tag: Option<String>,
    pub tree: Oid,
}

impl Binding {
    pub(super) fn new(pin: Pin, tree: Oid) -> Self {
        Self {
            commit: pin.commit,
            export_identity: pin.export_identity,
            observed_at: pin.observed_at,
            reference: pin.reference,
            tag: pin.tag,
            tree,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Row {
    pub blob: Option<Oid>,
    pub class: Class,
    pub domain: Domain,
    pub domain_evidence: String,
    pub evidence: String,
    pub label: Option<Label>,
    pub mode: String,
    pub path: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct Totals {
    pub classes: BTreeMap<Class, u64>,
    pub domains: BTreeMap<Domain, u64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Inventory {
    pub rows: Vec<Row>,
    pub totals: Totals,
}

impl Inventory {
    pub(super) fn of(mut rows: Vec<Row>) -> Self {
        rows.sort_by(|a, b| a.path.cmp(&b.path));
        let mut totals = Totals::default();
        for row in &rows {
            *totals.classes.entry(row.class).or_default() += 1;
            *totals.domains.entry(row.domain).or_default() += 1;
        }
        Self { rows, totals }
    }
}

/// The answer to one request.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Snapshot {
    pub bindings: BTreeMap<&'static str, Binding>,
    pub gaps: Vec<Gap>,
    #[serde(serialize_with = "by_commit")]
    pub inventories: BTreeMap<Oid, Inventory>,
    pub repository: Repository,
    pub rules_version: u32,
    pub schema_version: u32,
    pub scope: Scope,
}

fn by_commit<S: Serializer>(
    inventories: &BTreeMap<Oid, Inventory>,
    serializer: S,
) -> Result<S::Ok, S::Error> {
    serializer.collect_map(inventories.iter().map(|(oid, i)| (oid.as_str(), i)))
}

impl Snapshot {
    pub(super) fn empty(request: &Request) -> Self {
        Self {
            bindings: BTreeMap::new(),
            gaps: Vec::new(),
            inventories: BTreeMap::new(),
            repository: request.repository,
            rules_version: RULES_VERSION,
            schema_version: SCHEMA_VERSION,
            scope: request.scope,
        }
    }

    pub(super) fn gap(&mut self, target: Target, fault: Fault) {
        self.gaps.push(Gap {
            code: fault.code,
            path: fault.path,
            target: target.as_str(),
        });
    }

    /// The gaps by target, code and path (none first).
    pub(super) fn sorted(mut self) -> Self {
        self.gaps
            .sort_by(|a, b| (a.target, a.code, &a.path).cmp(&(b.target, b.code, &b.path)));
        self
    }

    /// The document as one line of compact JSON and a line feed: the same
    /// snapshot is always the same bytes.
    pub fn to_json(&self) -> String {
        let mut text = serde_json::to_string(self).expect("string keys and plain values");
        text.push('\n');
        text
    }
}
