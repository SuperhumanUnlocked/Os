//! The local port contract between an Os instance and its Observer
//! (BL-192 AP-6a, PL ruling): the Observer listens on the Os instance's port
//! plus [`OS_PORT_OFFSET`], and the one browser origin it serves is that Os
//! instance's page, `http://127.0.0.1:<Observer port - OS_PORT_OFFSET>`
//! (production 8080 → 8900, lane-1 18080 → 18900, lane-2 28080 → 28900).
//! There is no configuration key for either: the Os page derives the Observer
//! port the same way.

/// Observer port = Os (Caddy) port + this offset.
pub const OS_PORT_OFFSET: u16 = 820;

/// The only host the Observer binds and accepts in `Host` and `Origin`.
pub const LOOPBACK: &str = "127.0.0.1";

/// The Os port paired with `observer_port`, or `None` when it would not be a
/// valid port (1..=65535).
pub fn os_port(observer_port: u16) -> Option<u16> {
    observer_port
        .checked_sub(OS_PORT_OFFSET)
        .filter(|port| *port != 0)
}

/// The one allowed browser origin of the Observer on `observer_port`.
pub fn paired_origin(observer_port: u16) -> Option<String> {
    os_port(observer_port).map(|port| format!("http://{LOOPBACK}:{port}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_paired_origin_is_the_os_port_on_the_loopback() {
        for (observer, origin) in [
            (8900, Some("http://127.0.0.1:8080")),
            (18900, Some("http://127.0.0.1:18080")),
            (28900, Some("http://127.0.0.1:28080")),
            (821, Some("http://127.0.0.1:1")),
            (820, None),
            (1, None),
        ] {
            assert_eq!(paired_origin(observer).as_deref(), origin, "{observer}");
        }
    }
}
