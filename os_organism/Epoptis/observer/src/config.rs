//! The Observer's configuration: one JSON file per machine, read once at start.
//!
//! The schema is closed and typed:
//!
//! ```json
//! {
//!   "roots": { "production": "D:\\Os\\Prod\\current", "lane_1": "D:\\Os\\Dev_Lane1", "lane_2": null },
//!   "production_context": { "tools_root": "D:\\Os\\Prod\\tools", "instance_root": "D:\\Os\\Prod\\instance" },
//!   "instances": { "lane-1": {
//!     "port": 18900,
//!     "state_dir": "D:\\Os\\Dev_Lane1\\os_organism\\var\\data\\epoptis\\observer",
//!     "launcher_root": "D:\\Os\\Dev_Lane1",
//!     "scratch_dir": "D:\\Os\\Local\\epoptis-observer\\d580e23db668\\collector" } }
//! }
//! ```
//!
//! A root is an absolute path, or `null` when that root does not exist on this
//! machine. `production_context` is required when `roots.production` is set.
//! Per instance: `state_dir` never the production root or inside it;
//! `launcher_root` the lane root whose Dependency Reporter (and `.venv`) the
//! collector runs; `scratch_dir` the collector's reports and cache, never inside
//! a configured root, a `state_dir` or a `launcher_root`, never shared. Every
//! refusal names the file, the offending entry and its value. There is no
//! reload, overlay, environment override or fallback: what the file says is
//! what the Observer runs with, or it does not start.

use std::fmt;
use std::path::{Path, PathBuf};

use serde_json::{Map, Value};

const TOP_KEYS: [&str; 2] = ["instances", "roots"];
/// Optional top-level keys: absent is the same as `null`.
const OPTIONAL_TOP_KEYS: [&str; 1] = ["production_context"];
pub(crate) const ROOT_KEYS: [&str; 3] = ["production", "lane_1", "lane_2"];
const PRODUCTION_CONTEXT_KEYS: [&str; 2] = ["instance_root", "tools_root"];
const INSTANCE_KEYS: [&str; 4] = ["launcher_root", "port", "scratch_dir", "state_dir"];
/// Longest value echoed in a refusal; longer values are cut with `...`.
const VALUE_ECHO_LIMIT: usize = 120;

/// The three physical roots the Observer may watch; `None` = not applicable here.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Roots {
    pub production: Option<PathBuf>,
    pub lane_1: Option<PathBuf>,
    pub lane_2: Option<PathBuf>,
}

impl Roots {
    /// The roots in schema order, with their key names.
    pub fn entries(&self) -> [(&'static str, Option<&Path>); 3] {
        [
            ("production", self.production.as_deref()),
            ("lane_1", self.lane_1.as_deref()),
            ("lane_2", self.lane_2.as_deref()),
        ]
    }
}

/// What production is observed with besides its root.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProductionContext {
    pub tools_root: PathBuf,
    pub instance_root: PathBuf,
}

/// The validated configuration of the one instance this process runs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    pub path: PathBuf,
    pub roots: Roots,
    pub production_context: Option<ProductionContext>,
    pub instance: String,
    pub port: u16,
    /// The instance's state directory (created at start when absent).
    pub state_dir: PathBuf,
    /// The lane root whose Dependency Reporter launcher and `.venv` collect.
    pub launcher_root: PathBuf,
    /// The collector's attempt reports and cache (created when absent).
    pub scratch_dir: PathBuf,
    /// Every other instance of the file, in key order: the peers whose own
    /// database observations this instance relays (`relay`), and nothing else.
    pub peers: Vec<crate::relay::Declared>,
}

/// Why a configuration was refused.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RefusalKind {
    Unreadable,
    NotJson,
    WrongType,
    UnknownKey,
    MissingKey,
    RelativeRoot,
    DuplicateRoot,
    PortOutOfRange,
    /// The port minus [`crate::port_contract::OS_PORT_OFFSET`] is no valid port.
    NoPairedOsPort,
    DuplicatePort,
    RelativeStateDir,
    StateDirInProduction,
    SharedStateDir,
    /// `launcher_root`, `scratch_dir` or a `production_context` path is relative.
    RelativePath,
    /// `scratch_dir` is (inside) a configured root, a `state_dir` or a `launcher_root`.
    ScratchInside,
    SharedScratch,
    InstanceMissing,
}

/// One refused entry: the file, the entry (a dotted path), its value and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refusal {
    pub path: PathBuf,
    pub kind: RefusalKind,
    pub entry: String,
    pub value: String,
    pub detail: String,
}

impl fmt::Display for Refusal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "observer configuration refused: {}: {} = {}: {}",
            self.path.display(),
            self.entry,
            self.value,
            self.detail
        )
    }
}

impl std::error::Error for Refusal {}

/// Read `path` once and validate it for `instance`.
pub fn load(path: &Path, instance: &str) -> Result<Config, Refusal> {
    let bytes = std::fs::read(path).map_err(|error| Refusal {
        path: path.to_path_buf(),
        kind: RefusalKind::Unreadable,
        entry: "<file>".into(),
        value: "<unread>".into(),
        detail: format!("cannot be read: {error}"),
    })?;
    parse(path, &bytes, instance)
}

/// One validated instance declaration.
struct Declared<'a> {
    id: &'a str,
    port: u16,
    state_dir: (String, PathBuf),
    launcher_root: (String, PathBuf),
    scratch_dir: (String, PathBuf, Value),
}

/// Validate the file content `bytes` (read from `path`) for `instance`.
pub fn parse(path: &Path, bytes: &[u8], instance: &str) -> Result<Config, Refusal> {
    let refuse = |kind: RefusalKind, entry: &str, value: &str, detail: &str| Refusal {
        path: path.to_path_buf(),
        kind,
        entry: entry.to_string(),
        value: value.to_string(),
        detail: detail.to_string(),
    };
    let absolute = |fields: &Map<String, Value>,
                    key: &str,
                    entry: &str|
     -> Result<(String, PathBuf), Refusal> {
        let raw = &fields[key];
        let Value::String(text) = raw else {
            return Err(refuse(
                RefusalKind::WrongType,
                entry,
                &echo(raw),
                "must be an absolute path",
            ));
        };
        if !Path::new(text).is_absolute() {
            return Err(refuse(
                RefusalKind::RelativePath,
                entry,
                &echo(raw),
                "must be an absolute path",
            ));
        }
        Ok((normalize(text), PathBuf::from(text)))
    };
    let document: Value = serde_json::from_slice(bytes).map_err(|error| {
        refuse(
            RefusalKind::NotJson,
            "<document>",
            "<unparsed>",
            &format!("is not JSON: {error}"),
        )
    })?;
    let top = object(&document, "<document>")
        .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
    closed(top, &TOP_KEYS, &OPTIONAL_TOP_KEYS, "").map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;

    let roots_value = &top["roots"];
    let roots = object(roots_value, "roots")
        .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
    closed(roots, &ROOT_KEYS, &[], "roots.").map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;
    let mut seen: Vec<(&str, String)> = Vec::new();
    let mut resolved: [Option<PathBuf>; 3] = [None, None, None];
    for (slot, key) in ROOT_KEYS.iter().enumerate() {
        let entry = format!("roots.{key}");
        let value = &roots[*key];
        let text = match value {
            Value::Null => continue,
            Value::String(text) => text,
            other => {
                return Err(refuse(
                    RefusalKind::WrongType,
                    &entry,
                    &echo(other),
                    "must be an absolute path or null",
                ));
            }
        };
        let Some((normalized, root)) = root_path(text) else {
            return Err(refuse(
                RefusalKind::RelativeRoot,
                &entry,
                &echo(value),
                "must be an absolute path",
            ));
        };
        if let Some(other) = same_root(&seen, &normalized) {
            return Err(refuse(
                RefusalKind::DuplicateRoot,
                &entry,
                &echo(value),
                &format!("names the same root as roots.{other}"),
            ));
        }
        seen.push((key, normalized));
        resolved[slot] = Some(root);
    }

    let production_context = match top.get("production_context") {
        None | Some(Value::Null) => {
            if resolved[0].is_some() {
                return Err(refuse(
                    RefusalKind::MissingKey,
                    "production_context",
                    "<absent>",
                    "required when roots.production is set",
                ));
            }
            None
        }
        Some(value) => {
            let fields = object(value, "production_context")
                .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
            closed(fields, &PRODUCTION_CONTEXT_KEYS, &[], "production_context.")
                .map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;
            let (_, tools_root) = absolute(fields, "tools_root", "production_context.tools_root")?;
            let (_, instance_root) =
                absolute(fields, "instance_root", "production_context.instance_root")?;
            Some(ProductionContext {
                tools_root,
                instance_root,
            })
        }
    };

    let instances = object(&top["instances"], "instances")
        .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
    let production = resolved[0]
        .as_ref()
        .map(|path| normalize(&path.to_string_lossy()));
    let mut declared: Vec<Declared> = Vec::new();
    for (id, declaration) in instances {
        let prefix = format!("instances.{id}");
        let fields = object(declaration, &prefix)
            .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
        closed(fields, &INSTANCE_KEYS, &[], &format!("{prefix}."))
            .map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;
        let entry = format!("{prefix}.port");
        let raw = &fields["port"];
        let port = match raw {
            Value::Number(number) if number.is_u64() || number.is_i64() => {
                match number
                    .as_i64()
                    .and_then(|p| u16::try_from(p).ok())
                    .filter(|p| *p != 0)
                {
                    Some(port) => port,
                    None => {
                        return Err(refuse(
                            RefusalKind::PortOutOfRange,
                            &entry,
                            &echo(raw),
                            "must be in 1..=65535",
                        ));
                    }
                }
            }
            other => {
                return Err(refuse(
                    RefusalKind::WrongType,
                    &entry,
                    &echo(other),
                    "must be an integer",
                ));
            }
        };
        if crate::port_contract::os_port(port).is_none() {
            return Err(refuse(
                RefusalKind::NoPairedOsPort,
                &entry,
                &echo(raw),
                &format!(
                    "the paired Os port (port - {}) is not in 1..=65535",
                    crate::port_contract::OS_PORT_OFFSET
                ),
            ));
        }
        if let Some(other) = declared.iter().find(|known| known.port == port) {
            return Err(refuse(
                RefusalKind::DuplicatePort,
                &entry,
                &echo(raw),
                &format!("is already the port of instances.{}", other.id),
            ));
        }

        let entry = format!("{prefix}.state_dir");
        let raw = &fields["state_dir"];
        let Value::String(text) = raw else {
            return Err(refuse(
                RefusalKind::WrongType,
                &entry,
                &echo(raw),
                "must be an absolute path",
            ));
        };
        if !Path::new(text).is_absolute() {
            return Err(refuse(
                RefusalKind::RelativeStateDir,
                &entry,
                &echo(raw),
                "must be an absolute path",
            ));
        }
        let normalized = normalize(text);
        if let Some(production) = &production
            && inside(&normalized, production)
        {
            return Err(refuse(
                RefusalKind::StateDirInProduction,
                &entry,
                &echo(raw),
                "must not be roots.production or lie inside it",
            ));
        }
        if let Some(other) = declared
            .iter()
            .find(|known| known.state_dir.0 == normalized)
        {
            return Err(refuse(
                RefusalKind::SharedStateDir,
                &entry,
                &echo(raw),
                &format!("is already the state_dir of instances.{}", other.id),
            ));
        }
        let state_dir = (normalized, PathBuf::from(text));
        let launcher_root = absolute(fields, "launcher_root", &format!("{prefix}.launcher_root"))?;
        let (scratch, scratch_path) =
            absolute(fields, "scratch_dir", &format!("{prefix}.scratch_dir"))?;
        declared.push(Declared {
            id,
            port,
            state_dir,
            launcher_root,
            scratch_dir: (scratch, scratch_path, fields["scratch_dir"].clone()),
        });
    }
    // The scratch directory against every place it must stay out of.
    for (index, this) in declared.iter().enumerate() {
        let entry = format!("instances.{}.scratch_dir", this.id);
        let (scratch, _, raw) = &this.scratch_dir;
        let mut forbidden: Vec<(String, String)> = ROOT_KEYS
            .iter()
            .zip(seen_roots(&resolved))
            .filter_map(|(key, root)| root.map(|root| (format!("roots.{key}"), root)))
            .collect();
        for other in &declared {
            forbidden.push((
                format!("instances.{}.state_dir", other.id),
                other.state_dir.0.clone(),
            ));
            forbidden.push((
                format!("instances.{}.launcher_root", other.id),
                other.launcher_root.0.clone(),
            ));
        }
        if let Some((name, _)) = forbidden.iter().find(|(_, place)| inside(scratch, place)) {
            return Err(refuse(
                RefusalKind::ScratchInside,
                &entry,
                &echo(raw),
                &format!("must not be {name} or lie inside it"),
            ));
        }
        if let Some(other) = declared[..index]
            .iter()
            .find(|other| other.scratch_dir.0 == *scratch)
        {
            return Err(refuse(
                RefusalKind::SharedScratch,
                &entry,
                &echo(raw),
                &format!("is already the scratch_dir of instances.{}", other.id),
            ));
        }
    }
    let peers: Vec<crate::relay::Declared> = declared
        .iter()
        .filter(|known| known.id != instance)
        .map(|known| crate::relay::Declared {
            instance: known.id.to_string(),
            port: known.port,
            launcher_root: known.launcher_root.1.clone(),
        })
        .collect();
    let Some(this) = declared.into_iter().find(|known| known.id == instance) else {
        return Err(refuse(
            RefusalKind::InstanceMissing,
            &format!("instances.{instance}"),
            "<absent>",
            "the requested instance is not declared",
        ));
    };
    let [production, lane_1, lane_2] = resolved;
    Ok(Config {
        path: path.to_path_buf(),
        roots: Roots {
            production,
            lane_1,
            lane_2,
        },
        production_context,
        instance: instance.to_string(),
        port: this.port,
        state_dir: this.state_dir.1,
        launcher_root: this.launcher_root.1,
        scratch_dir: this.scratch_dir.1,
        peers,
    })
}

/// One configured root's text as its identity and path; `None` when it is not
/// absolute. Shared with the source inventory (`source_reporting`).
pub(crate) fn root_path(text: &str) -> Option<(String, PathBuf)> {
    let path = PathBuf::from(text);
    path.is_absolute().then(|| (normalize(text), path))
}

/// The key among `seen` (key, identity) that names the same root.
pub(crate) fn same_root<'a>(seen: &[(&'a str, String)], identity: &str) -> Option<&'a str> {
    seen.iter()
        .find(|(_, known)| known == identity)
        .map(|(key, _)| *key)
}

/// The normalized configured roots in schema order.
fn seen_roots(resolved: &[Option<PathBuf>; 3]) -> [Option<String>; 3] {
    resolved
        .clone()
        .map(|root| root.map(|path| normalize(&path.to_string_lossy())))
}

/// `path` is `place` or lies inside it (normalized forms).
pub(crate) fn inside(path: &str, place: &str) -> bool {
    path == place || path.starts_with(&format!("{place}\\"))
}

type Shape = (String, String, String);

/// `value` as an object, or (entry, value, detail) naming `entry`.
fn object<'a>(value: &'a Value, entry: &str) -> Result<&'a Map<String, Value>, Shape> {
    value.as_object().ok_or_else(|| {
        (
            entry.to_string(),
            echo(value),
            "must be a JSON object".to_string(),
        )
    })
}

/// Refuse the first unknown key, then the first missing required one, in key
/// order. `optional` keys may be absent.
fn closed(
    map: &Map<String, Value>,
    allowed: &[&str],
    optional: &[&str],
    prefix: &str,
) -> Result<(), (RefusalKind, String, String, String)> {
    if let Some((key, value)) = map
        .iter()
        .find(|(key, _)| !allowed.contains(&key.as_str()) && !optional.contains(&key.as_str()))
    {
        return Err((
            RefusalKind::UnknownKey,
            format!("{prefix}{key}"),
            echo(value),
            "unknown key".to_string(),
        ));
    }
    if let Some(key) = allowed.iter().find(|key| !map.contains_key(**key)) {
        return Err((
            RefusalKind::MissingKey,
            format!("{prefix}{key}"),
            "<absent>".to_string(),
            "required key is missing".to_string(),
        ));
    }
    Ok(())
}

/// The value as compact JSON, cut to `VALUE_ECHO_LIMIT` characters.
fn echo(value: &Value) -> String {
    let text = value.to_string();
    if text.chars().count() <= VALUE_ECHO_LIMIT {
        text
    } else {
        let cut: String = text.chars().take(VALUE_ECHO_LIMIT).collect();
        format!("{cut}...")
    }
}

/// Windows path identity for the duplicate check: case-insensitive, either
/// separator, no trailing separator.
pub(crate) fn normalize(text: &str) -> String {
    text.replace('/', "\\")
        .trim_end_matches('\\')
        .to_lowercase()
}

#[cfg(test)]
mod tests {
    use super::*;

    const FILE: &str = r"D:\machine\observer.local.json";
    /// The extra keys every instance declaration needs, for instance 1 and 2.
    const X1: &str = r#""launcher_root":"D:\\Os","scratch_dir":"D:\\Temp\\s1""#;
    const X2: &str = r#""launcher_root":"D:\\Os2","scratch_dir":"D:\\Temp\\s2""#;
    const CTX: &str = r#""production_context":{"tools_root":"D:\\Prod\\tools","instance_root":"D:\\Prod\\instance"}"#;

    fn run(text: &str, instance: &str) -> Result<Config, Refusal> {
        parse(Path::new(FILE), text.as_bytes(), instance)
    }

    #[test]
    fn a_complete_file_yields_the_requested_instance_and_every_root() {
        let text = format!(
            r#"{{"roots":{{"production":"D:\\Prod\\current","lane_1":"D:\\Os","lane_2":null}},{CTX},
                "instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\Os\\state",{X1}}},
                             "lane-2":{{"port":28900,"state_dir":"D:\\Os2\\state",{X2}}}}}}}"#
        );
        let config = run(&text, "lane-2").expect("valid configuration");
        assert_eq!(config.instance, "lane-2");
        assert_eq!(config.port, 28900);
        assert_eq!(config.state_dir, PathBuf::from(r"D:\Os2\state"));
        assert_eq!(config.launcher_root, PathBuf::from(r"D:\Os2"));
        assert_eq!(config.scratch_dir, PathBuf::from(r"D:\Temp\s2"));
        assert_eq!(
            config.production_context,
            Some(ProductionContext {
                tools_root: PathBuf::from(r"D:\Prod\tools"),
                instance_root: PathBuf::from(r"D:\Prod\instance"),
            })
        );
        assert_eq!(config.path, PathBuf::from(FILE));
        assert_eq!(
            config.roots,
            Roots {
                production: Some(PathBuf::from(r"D:\Prod\current")),
                lane_1: Some(PathBuf::from(r"D:\Os")),
                lane_2: None,
            }
        );
    }

    /// Every refusal names the file, the offending entry and its value.
    #[test]
    fn every_invalid_configuration_is_refused_naming_entry_and_value() {
        const ROOTS: &str = r#""roots":{"production":null,"lane_1":"D:\\Os","lane_2":"D:\\Os2"}"#;
        let one = format!(r#""instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\S1",{X1}}}}}"#);
        let inst = |body: &str| format!(r#"{{{ROOTS},"instances":{{"lane-1":{{{body}}}}}}}"#);
        let cases: Vec<(&str, String, RefusalKind, &str, &str)> = vec![
            (
                "not json",
                "{".into(),
                RefusalKind::NotJson,
                "<document>",
                "<unparsed>",
            ),
            (
                "not an object",
                "[]".into(),
                RefusalKind::WrongType,
                "<document>",
                "[]",
            ),
            (
                "unknown top-level key (launcher_root belongs to an instance)",
                format!(r#"{{{ROOTS},{one},"launcher_root":"D:\\uv"}}"#),
                RefusalKind::UnknownKey,
                "launcher_root",
                r#""D:\\uv""#,
            ),
            (
                "unknown root key",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":null,"lane_2":null,"lane_3":"D:\\X"}},{one}}}"#
                ),
                RefusalKind::UnknownKey,
                "roots.lane_3",
                r#""D:\\X""#,
            ),
            (
                "unknown instance key",
                inst(&format!(
                    r#""port":18900,"state_dir":"D:\\S1",{X1},"host":"0.0.0.0""#
                )),
                RefusalKind::UnknownKey,
                "instances.lane-1.host",
                r#""0.0.0.0""#,
            ),
            (
                "missing root key",
                format!(r#"{{"roots":{{"production":null,"lane_1":null}},{one}}}"#),
                RefusalKind::MissingKey,
                "roots.lane_2",
                "<absent>",
            ),
            (
                "missing instances",
                format!("{{{ROOTS}}}"),
                RefusalKind::MissingKey,
                "instances",
                "<absent>",
            ),
            (
                "missing launcher_root",
                inst(r#""port":18900,"state_dir":"D:\\S1","scratch_dir":"D:\\Temp\\s1""#),
                RefusalKind::MissingKey,
                "instances.lane-1.launcher_root",
                "<absent>",
            ),
            (
                "missing scratch_dir",
                inst(r#""port":18900,"state_dir":"D:\\S1","launcher_root":"D:\\Os""#),
                RefusalKind::MissingKey,
                "instances.lane-1.scratch_dir",
                "<absent>",
            ),
            (
                "missing production_context with a production root",
                format!(
                    r#"{{"roots":{{"production":"D:\\Prod","lane_1":"D:\\Os","lane_2":null}},{one}}}"#
                ),
                RefusalKind::MissingKey,
                "production_context",
                "<absent>",
            ),
            (
                "relative production tools_root",
                format!(
                    r#"{{"roots":{{"production":"D:\\Prod","lane_1":"D:\\Os","lane_2":null}},"production_context":{{"tools_root":"tools","instance_root":"D:\\I"}},{one}}}"#
                ),
                RefusalKind::RelativePath,
                "production_context.tools_root",
                r#""tools""#,
            ),
            (
                "requested instance missing",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-2":{{"port":28900,"state_dir":"D:\\S2",{X2}}}}}}}"#
                ),
                RefusalKind::InstanceMissing,
                "instances.lane-1",
                "<absent>",
            ),
            (
                "port above range",
                inst(&format!(r#""port":65536,"state_dir":"D:\\S1",{X1}"#)),
                RefusalKind::PortOutOfRange,
                "instances.lane-1.port",
                "65536",
            ),
            (
                "port without a paired Os port",
                inst(&format!(r#""port":820,"state_dir":"D:\\S1",{X1}"#)),
                RefusalKind::NoPairedOsPort,
                "instances.lane-1.port",
                "820",
            ),
            (
                "port not an integer",
                inst(&format!(r#""port":"18900","state_dir":"D:\\S1",{X1}"#)),
                RefusalKind::WrongType,
                "instances.lane-1.port",
                r#""18900""#,
            ),
            (
                "duplicate port",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\S1",{X1}}},"lane-2":{{"port":18900,"state_dir":"D:\\S2",{X2}}}}}}}"#
                ),
                RefusalKind::DuplicatePort,
                "instances.lane-2.port",
                "18900",
            ),
            (
                "relative root",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":"Gepetto_Os","lane_2":null}},{one}}}"#
                ),
                RefusalKind::RelativeRoot,
                "roots.lane_1",
                r#""Gepetto_Os""#,
            ),
            (
                "duplicate root, other case and trailing separator",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":"D:\\Os","lane_2":"d:/os\\"}},{one}}}"#
                ),
                RefusalKind::DuplicateRoot,
                "roots.lane_2",
                r#""d:/os\\""#,
            ),
            (
                "relative state_dir",
                inst(&format!(r#""port":18900,"state_dir":"var\\data",{X1}"#)),
                RefusalKind::RelativeStateDir,
                "instances.lane-1.state_dir",
                r#""var\\data""#,
            ),
            (
                "state_dir inside the production root",
                format!(
                    r#"{{"roots":{{"production":"D:\\Prod","lane_1":"D:\\Os","lane_2":null}},{CTX},"instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\Prod\\var",{X1}}}}}}}"#
                ),
                RefusalKind::StateDirInProduction,
                "instances.lane-1.state_dir",
                r#""D:\\Prod\\var""#,
            ),
            (
                "state_dir shared by two instances",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\S1",{X1}}},"lane-2":{{"port":28900,"state_dir":"d:/s1",{X2}}}}}}}"#
                ),
                RefusalKind::SharedStateDir,
                "instances.lane-2.state_dir",
                r#""d:/s1""#,
            ),
            (
                "relative launcher_root",
                inst(
                    r#""port":18900,"state_dir":"D:\\S1","launcher_root":"Os","scratch_dir":"D:\\Temp\\s1""#,
                ),
                RefusalKind::RelativePath,
                "instances.lane-1.launcher_root",
                r#""Os""#,
            ),
            (
                "relative scratch_dir",
                inst(
                    r#""port":18900,"state_dir":"D:\\S1","launcher_root":"D:\\Os","scratch_dir":"Temp""#,
                ),
                RefusalKind::RelativePath,
                "instances.lane-1.scratch_dir",
                r#""Temp""#,
            ),
            (
                "scratch_dir inside a configured root",
                inst(
                    r#""port":18900,"state_dir":"D:\\S1","launcher_root":"D:\\L","scratch_dir":"D:\\Os2\\scratch""#,
                ),
                RefusalKind::ScratchInside,
                "instances.lane-1.scratch_dir",
                r#""D:\\Os2\\scratch""#,
            ),
            (
                "scratch_dir inside the state_dir",
                inst(
                    r#""port":18900,"state_dir":"D:\\S1","launcher_root":"D:\\L","scratch_dir":"D:\\S1\\scratch""#,
                ),
                RefusalKind::ScratchInside,
                "instances.lane-1.scratch_dir",
                r#""D:\\S1\\scratch""#,
            ),
            (
                "scratch_dir equal to the launcher_root",
                inst(
                    r#""port":18900,"state_dir":"D:\\S1","launcher_root":"D:\\L","scratch_dir":"d:/l/""#,
                ),
                RefusalKind::ScratchInside,
                "instances.lane-1.scratch_dir",
                r#""d:/l/""#,
            ),
            (
                "scratch_dir shared by two instances",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-1":{{"port":18900,"state_dir":"D:\\S1",{X1}}},"lane-2":{{"port":28900,"state_dir":"D:\\S2","launcher_root":"D:\\Os2","scratch_dir":"D:\\Temp\\s1"}}}}}}"#
                ),
                RefusalKind::SharedScratch,
                "instances.lane-2.scratch_dir",
                r#""D:\\Temp\\s1""#,
            ),
        ];
        for (name, text, kind, entry, value) in &cases {
            let refusal = run(text, "lane-1").expect_err(name);
            assert_eq!(
                (refusal.kind, refusal.entry.as_str(), refusal.value.as_str()),
                (*kind, *entry, *value),
                "{name}"
            );
            let rendered = refusal.to_string();
            assert!(
                rendered.contains(FILE) && rendered.contains(entry),
                "{name}: {rendered}"
            );
        }
    }
}
