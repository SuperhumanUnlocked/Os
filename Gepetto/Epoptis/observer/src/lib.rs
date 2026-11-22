//! Epoptis Observer library: configuration, durable state, timestamps. The
//! `epoptis-observer` binary (`main.rs`) is its command line; a later collector
//! (BL-192 AP-5) drives the batch API in [`state`].

pub mod config;
pub mod state;
pub mod timestamp;
