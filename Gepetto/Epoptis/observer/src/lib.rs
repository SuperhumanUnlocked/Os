//! Epoptis Observer library: configuration, durable state, change triggers,
//! coordination, timestamps. The `epoptis-observer` binary (`main.rs`) is its
//! command line; a later collector (BL-192 AP-5) plugs into the
//! [`coordinator::Collector`] seam.

pub mod change;
pub mod collector;
pub mod config;
pub mod console;
pub mod coordinator;
pub mod runner;
pub mod schedule;
pub mod state;
pub mod timestamp;
