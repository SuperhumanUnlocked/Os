//! Epoptis Observer library: configuration, durable state, change triggers,
//! coordination, the Reporter collector, the instance-bound read listener,
//! the orderly stop and timestamps. The `epoptis-observer` binary (`main.rs`)
//! is its command line.

pub mod change;
pub mod collector;
pub mod config;
pub mod console;
pub mod control;
pub mod coordinator;
pub mod port_contract;
pub mod relay;
pub mod runner;
pub mod schedule;
pub mod serve;
pub mod state;
pub mod stop;
pub mod timestamp;
