//! The Observer's configuration: one JSON file per machine, read once at start.
//!
//! The schema is closed and typed:
//!
//! ```json
//! {
//!   "roots": { "production": "D:\\Gepetto_Prod\\current", "lane_1": "D:\\Gepetto_Os", "lane_2": null },
//!   "instances": { "lane-1": { "port": 18900 } }
//! }
//! ```
//!
//! A root is an absolute path, or `null` when that root does not exist on this
//! machine. Every refusal names the file, the offending entry and its value. There
//! is no reload, overlay, environment override or fallback: what the file says is
//! what the Observer runs with, or it does not start.

use std::fmt;
use std::path::{Path, PathBuf};

use serde_json::{Map, Value};

const TOP_KEYS: [&str; 2] = ["instances", "roots"];
const ROOT_KEYS: [&str; 3] = ["production", "lane_1", "lane_2"];
const INSTANCE_KEYS: [&str; 1] = ["port"];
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

/// The validated configuration of the one instance this process runs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    pub path: PathBuf,
    pub roots: Roots,
    pub instance: String,
    pub port: u16,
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
    DuplicatePort,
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

/// Validate the file content `bytes` (read from `path`) for `instance`.
pub fn parse(path: &Path, bytes: &[u8], instance: &str) -> Result<Config, Refusal> {
    let refuse = |kind: RefusalKind, entry: &str, value: &str, detail: &str| Refusal {
        path: path.to_path_buf(),
        kind,
        entry: entry.to_string(),
        value: value.to_string(),
        detail: detail.to_string(),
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
    closed(top, &TOP_KEYS, "").map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;

    let roots_value = &top["roots"];
    let roots = object(roots_value, "roots")
        .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
    closed(roots, &ROOT_KEYS, "roots.").map_err(|(k, e, v, d)| refuse(k, &e, &v, &d))?;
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
        if !Path::new(text).is_absolute() {
            return Err(refuse(
                RefusalKind::RelativeRoot,
                &entry,
                &echo(value),
                "must be an absolute path",
            ));
        }
        let normalized = normalize(text);
        if let Some((other, _)) = seen.iter().find(|(_, known)| *known == normalized) {
            return Err(refuse(
                RefusalKind::DuplicateRoot,
                &entry,
                &echo(value),
                &format!("names the same root as roots.{other}"),
            ));
        }
        seen.push((key, normalized));
        resolved[slot] = Some(PathBuf::from(text));
    }

    let instances = object(&top["instances"], "instances")
        .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
    let mut ports: Vec<(&str, u16)> = Vec::new();
    for (id, declaration) in instances {
        let prefix = format!("instances.{id}");
        let fields = object(declaration, &prefix)
            .map_err(|(e, v, d)| refuse(RefusalKind::WrongType, &e, &v, &d))?;
        closed(fields, &INSTANCE_KEYS, &format!("{prefix}."))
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
        if let Some((other, _)) = ports.iter().find(|(_, known)| *known == port) {
            return Err(refuse(
                RefusalKind::DuplicatePort,
                &entry,
                &echo(raw),
                &format!("is already the port of instances.{other}"),
            ));
        }
        ports.push((id, port));
    }
    let Some((_, port)) = ports.iter().find(|(id, _)| *id == instance) else {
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
        instance: instance.to_string(),
        port: *port,
    })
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

/// Refuse the first unknown key, then the first missing one, in key order.
fn closed(
    map: &Map<String, Value>,
    allowed: &[&str],
    prefix: &str,
) -> Result<(), (RefusalKind, String, String, String)> {
    if let Some((key, value)) = map.iter().find(|(key, _)| !allowed.contains(&key.as_str())) {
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
fn normalize(text: &str) -> String {
    text.replace('/', "\\")
        .trim_end_matches('\\')
        .to_lowercase()
}

#[cfg(test)]
mod tests {
    use super::*;

    const FILE: &str = r"D:\machine\observer.local.json";

    fn run(text: &str, instance: &str) -> Result<Config, Refusal> {
        parse(Path::new(FILE), text.as_bytes(), instance)
    }

    #[test]
    fn a_complete_file_yields_the_requested_instance_and_every_root() {
        let config = run(
            r#"{"roots":{"production":"D:\\Prod\\current","lane_1":"D:\\Os","lane_2":null},
                "instances":{"lane-1":{"port":18900},"lane-2":{"port":28900}}}"#,
            "lane-2",
        )
        .expect("valid configuration");
        assert_eq!(config.instance, "lane-2");
        assert_eq!(config.port, 28900);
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
        const ONE: &str = r#""instances":{"lane-1":{"port":18900}}"#;
        let cases: &[(&str, String, RefusalKind, &str, &str)] = &[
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
                "unknown top-level key",
                format!(r#"{{{ROOTS},{ONE},"reload":true}}"#),
                RefusalKind::UnknownKey,
                "reload",
                "true",
            ),
            (
                "unknown root key",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":null,"lane_2":null,"lane_3":"D:\\X"}},{ONE}}}"#
                ),
                RefusalKind::UnknownKey,
                "roots.lane_3",
                r#""D:\\X""#,
            ),
            (
                "unknown instance key",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-1":{{"port":18900,"host":"0.0.0.0"}}}}}}"#
                ),
                RefusalKind::UnknownKey,
                "instances.lane-1.host",
                r#""0.0.0.0""#,
            ),
            (
                "missing root key",
                format!(r#"{{"roots":{{"production":null,"lane_1":null}},{ONE}}}"#),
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
                "missing port",
                format!(r#"{{{ROOTS},"instances":{{"lane-1":{{}}}}}}"#),
                RefusalKind::MissingKey,
                "instances.lane-1.port",
                "<absent>",
            ),
            (
                "requested instance missing",
                format!(r#"{{{ROOTS},"instances":{{"lane-2":{{"port":28900}}}}}}"#),
                RefusalKind::InstanceMissing,
                "instances.lane-1",
                "<absent>",
            ),
            (
                "port zero",
                format!(r#"{{{ROOTS},"instances":{{"lane-1":{{"port":0}}}}}}"#),
                RefusalKind::PortOutOfRange,
                "instances.lane-1.port",
                "0",
            ),
            (
                "port above range",
                format!(r#"{{{ROOTS},"instances":{{"lane-1":{{"port":65536}}}}}}"#),
                RefusalKind::PortOutOfRange,
                "instances.lane-1.port",
                "65536",
            ),
            (
                "negative port",
                format!(r#"{{{ROOTS},"instances":{{"lane-1":{{"port":-1}}}}}}"#),
                RefusalKind::PortOutOfRange,
                "instances.lane-1.port",
                "-1",
            ),
            (
                "port not an integer",
                format!(r#"{{{ROOTS},"instances":{{"lane-1":{{"port":"18900"}}}}}}"#),
                RefusalKind::WrongType,
                "instances.lane-1.port",
                r#""18900""#,
            ),
            (
                "duplicate port",
                format!(
                    r#"{{{ROOTS},"instances":{{"lane-1":{{"port":18900}},"lane-2":{{"port":18900}}}}}}"#
                ),
                RefusalKind::DuplicatePort,
                "instances.lane-2.port",
                "18900",
            ),
            (
                "relative root",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":"Gepetto_Os","lane_2":null}},{ONE}}}"#
                ),
                RefusalKind::RelativeRoot,
                "roots.lane_1",
                r#""Gepetto_Os""#,
            ),
            (
                "drive-relative root",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":"D:Gepetto_Os","lane_2":null}},{ONE}}}"#
                ),
                RefusalKind::RelativeRoot,
                "roots.lane_1",
                r#""D:Gepetto_Os""#,
            ),
            (
                "root not a string",
                format!(r#"{{"roots":{{"production":7,"lane_1":null,"lane_2":null}},{ONE}}}"#),
                RefusalKind::WrongType,
                "roots.production",
                "7",
            ),
            (
                "duplicate root, other case and trailing separator",
                format!(
                    r#"{{"roots":{{"production":null,"lane_1":"D:\\Os","lane_2":"d:/os\\"}},{ONE}}}"#
                ),
                RefusalKind::DuplicateRoot,
                "roots.lane_2",
                r#""d:/os\\""#,
            ),
        ];
        for (name, text, kind, entry, value) in cases {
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
