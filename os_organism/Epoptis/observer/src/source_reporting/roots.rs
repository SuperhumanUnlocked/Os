//! The configured roots of the Observer's machine file, for the inventory.
//!
//! The instance parser (`config::parse`) refuses a whole file for any defect.
//! Here one bad root costs only its own environment: a missing, null,
//! non-text or relative root is left out, and so are both sides of a
//! collision. An unreadable file, an unknown or repeated key in the
//! projection, or `roots` that is no object leaves every environment out.
//! The path and collision checks themselves are `config`'s.

use std::fmt;
use std::io::Read as _;
use std::path::{Path, PathBuf};

use serde::de::{IgnoredAny, MapAccess, SeqAccess, Visitor};
use serde::{Deserialize, Deserializer};

use super::contract::{MAX_INPUT_BYTES, Object};
use crate::change::{RootKey, configured_roots};
use crate::config::{ROOT_KEYS, Roots, root_path, same_root};

/// The usable roots of the machine file at `path`; empty when the file as a
/// whole is unusable.
pub(super) fn load(path: &Path) -> Vec<(RootKey, PathBuf)> {
    let mut bytes = Vec::new();
    let read = std::fs::File::open(path)
        .and_then(|file| file.take(MAX_INPUT_BYTES + 1).read_to_end(&mut bytes));
    if read.is_err() || bytes.len() as u64 > MAX_INPUT_BYTES {
        return Vec::new();
    }
    parse(&bytes).map_or_else(Vec::new, |roots| configured_roots(&roots))
}

pub(super) fn parse(bytes: &[u8]) -> Option<Roots> {
    let Object(document) = serde_json::from_slice::<Object<Document>>(bytes).ok()?;
    let Object(block) = document.roots;
    let named: Vec<(&str, String, PathBuf)> = ROOT_KEYS
        .into_iter()
        .zip([block.production, block.lane_1, block.lane_2])
        .filter_map(|(key, field)| {
            let (identity, path) = root_path(&field.0?)?;
            Some((key, identity, path))
        })
        .collect();
    let usable = |key: &str| {
        let (_, identity, path) = named.iter().find(|(known, ..)| *known == key)?;
        let others: Vec<(&str, String)> = named
            .iter()
            .filter(|(known, ..)| *known != key)
            .map(|(known, identity, _)| (*known, identity.clone()))
            .collect();
        same_root(&others, identity).is_none().then(|| path.clone())
    };
    let [production, lane_1, lane_2] = ROOT_KEYS.map(usable);
    Some(Roots {
        production,
        lane_1,
        lane_2,
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Document {
    roots: Object<Block>,
    // Known, not read: the inventory needs no instance and no context.
    #[serde(default, rename = "instances")]
    _instances: Option<IgnoredAny>,
    #[serde(default, rename = "production_context")]
    _production_context: Option<IgnoredAny>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Block {
    #[serde(default)]
    production: Root,
    #[serde(default)]
    lane_1: Root,
    #[serde(default)]
    lane_2: Root,
}

/// A root's text; `None` for a value of any other type.
#[derive(Default)]
struct Root(Option<String>);

impl<'de> Deserialize<'de> for Root {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct Any;
        impl<'de> Visitor<'de> for Any {
            type Value = Root;

            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a root")
            }
            fn visit_str<E>(self, text: &str) -> Result<Root, E> {
                Ok(Root(Some(text.to_string())))
            }
            fn visit_unit<E>(self) -> Result<Root, E> {
                Ok(Root(None))
            }
            fn visit_bool<E>(self, _: bool) -> Result<Root, E> {
                Ok(Root(None))
            }
            fn visit_i64<E>(self, _: i64) -> Result<Root, E> {
                Ok(Root(None))
            }
            fn visit_u64<E>(self, _: u64) -> Result<Root, E> {
                Ok(Root(None))
            }
            fn visit_f64<E>(self, _: f64) -> Result<Root, E> {
                Ok(Root(None))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Root, A::Error> {
                while seq.next_element::<IgnoredAny>()?.is_some() {}
                Ok(Root(None))
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Root, A::Error> {
                while map.next_entry::<IgnoredAny, IgnoredAny>()?.is_some() {}
                Ok(Root(None))
            }
        }
        deserializer.deserialize_any(Any)
    }
}
