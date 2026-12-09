//! The package layout of a watched tree (BL-205): which directory holds its
//! code, so the package-relative rows of [`super::WATCH_TABLE`] are found in a
//! release of either layout.
//!
//! The rules are those of `persistence.release_manifest` (and their copy in
//! `Epoptis.dependency_reporting.worlds`), reduced to what decides the layout:
//!
//! - no `release.json` at the root: a development checkout of this code, whose
//!   package is `os_organism`;
//! - a `release.json` with `schema_version` 1 and exactly the v1 keys: a v1
//!   release, layout `Gepetto` (v1 predates the `package` key);
//! - `schema_version` 2 with exactly the v1 keys plus `package`, the package
//!   one of [`LAYOUTS`] and `<package>/__init__.py` listed in the release's
//!   `release.files.sha256`: that package;
//! - anything else (unreadable, not JSON, an unknown schema, a key set that is
//!   not closed, an unknown or unlisted package): no validated layout, and the
//!   package-relative rows do not apply to that root.
//!
//! Value rules (digests, commit, timestamps) stay with the Python readers: the
//! Observer only needs where the code is, never whether a release is productive.

use std::path::Path;

/// The manifest beside a release's code.
pub const MANIFEST_NAME: &str = "release.json";
/// The release's file listing (`<sha256>  <path>` lines).
pub const FILE_LISTING_NAME: &str = "release.files.sha256";
/// The package of a development checkout: the code this Observer is built from.
pub const DEV_PACKAGE: &str = "os_organism";
/// The packages a manifest may name, as `persistence.release_manifest.LAYOUTS`.
pub const LAYOUTS: &[&str] = &["Gepetto", "os_organism"];
/// The package of every manifest v1.
pub const V1_PACKAGE: &str = "Gepetto";

const V1_KEYS: &[&str] = &[
    "schema_version",
    "tag",
    "commit",
    "source_digest",
    "tree_digest",
    "lock_digest",
    "python",
    "uv_version",
    "materializer_version",
    "caddy",
    "venv_digest",
    "rehearsal",
    "materialized_at",
];

/// The package directory of the tree under `root`, or `None` when the tree
/// states no layout that validates.
pub fn package_dir(root: &Path) -> Option<&'static str> {
    let bytes = match std::fs::read(root.join(MANIFEST_NAME)) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Some(DEV_PACKAGE),
        Err(_) => return None,
    };
    let serde_json::Value::Object(data) = serde_json::from_slice(&bytes).ok()? else {
        return None;
    };
    let closed = |extra: Option<&str>| {
        data.len() == V1_KEYS.len() + usize::from(extra.is_some())
            && V1_KEYS
                .iter()
                .chain(extra.iter())
                .all(|key| data.contains_key(*key))
    };
    match data.get("schema_version")?.as_u64()? {
        1 if closed(None) => Some(V1_PACKAGE),
        2 if closed(Some("package")) => {
            let package = data.get("package")?.as_str()?;
            let package = *LAYOUTS.iter().find(|known| **known == package)?;
            listed(root, &format!("{package}/__init__.py")).then_some(package)
        }
        _ => None,
    }
}

fn listed(root: &Path, entry: &str) -> bool {
    std::fs::read_to_string(root.join(FILE_LISTING_NAME)).is_ok_and(|text| {
        text.lines()
            .filter_map(|line| line.split_once("  "))
            .any(|(_, path)| path == entry)
    })
}
