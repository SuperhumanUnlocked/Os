//! Request parsing, and the pipe itself (rights, first instance, framing
//! limits) on a real named pipe.

use std::os::windows::fs::OpenOptionsExt as _;

use serde_json::json;
use windows_sys::Win32::Foundation::{GENERIC_READ, GENERIC_WRITE};
use windows_sys::Win32::Security::{
    ACCESS_ALLOWED_ACE, ACE_HEADER, ACL, DACL_SECURITY_INFORMATION, EqualSid, GetAce,
    GetKernelObjectSecurity, GetSecurityDescriptorDacl,
};
use windows_sys::Win32::Storage::FileSystem::READ_CONTROL;

use super::*;

fn me() -> Instance {
    Instance {
        instance: "lane-1".into(),
        start_id: "1795000000000-42".into(),
    }
}

/// Unknown keys and values, missing or foreign fields, a wrong instance:
/// refused with a reason and the action id when one was readable.
#[test]
fn every_malformed_or_unknown_request_is_refused_with_a_reason() {
    let me = me();
    let start = me.start_id.as_str();
    let scan = |extra: Value| {
        let mut base = json!({"action_id": "a1", "start_id": start, "action": "request_scan",
                              "scope": "lane_1", "mode": "normal"});
        for (k, v) in extra.as_object().unwrap() {
            if v.is_null() {
                base.as_object_mut().unwrap().remove(k);
            } else {
                base[k] = v.clone();
            }
        }
        base.to_string()
    };
    // (case, line, reason, action_id echoed)
    let table: Vec<(&str, String, Reason, Option<&str>)> = vec![
        ("not JSON", "{".into(), Reason::Malformed, None),
        ("not an object", "[1]".into(), Reason::Malformed, None),
        (
            "unknown key",
            scan(json!({"subjects": []})),
            Reason::UnknownField,
            Some("a1"),
        ),
        (
            "missing action_id",
            scan(json!({"action_id": null})),
            Reason::MissingField,
            None,
        ),
        (
            "action_id outside the charset",
            scan(json!({"action_id": "a b"})),
            Reason::InvalidValue,
            None,
        ),
        (
            "action_id too long",
            scan(json!({"action_id": "a".repeat(65)})),
            Reason::InvalidValue,
            None,
        ),
        (
            "unknown action",
            scan(json!({"action": "shutdown"})),
            Reason::InvalidValue,
            Some("a1"),
        ),
        (
            "unknown scope",
            scan(json!({"scope": "staging"})),
            Reason::InvalidValue,
            Some("a1"),
        ),
        (
            "unknown mode",
            scan(json!({"mode": "force"})),
            Reason::InvalidValue,
            Some("a1"),
        ),
        (
            "mode missing",
            scan(json!({"mode": null})),
            Reason::MissingField,
            Some("a1"),
        ),
        (
            "start_id missing",
            scan(json!({"start_id": null})),
            Reason::MissingField,
            Some("a1"),
        ),
        (
            "a world as the guard of a scan (only dependency or database)",
            scan(json!({"guard": "uv-world-root"})),
            Reason::UnknownGuard,
            Some("a1"),
        ),
        (
            "cadence on a scan",
            scan(json!({"cadence": "Daily"})),
            Reason::UnexpectedField,
            Some("a1"),
        ),
        (
            "wrong start_id",
            scan(json!({"start_id": "1-1"})),
            Reason::WrongInstance,
            Some("a1"),
        ),
        (
            "scope not a string",
            scan(json!({"scope": 1})),
            Reason::InvalidValue,
            Some("a1"),
        ),
        (
            "unknown cadence",
            json!({"action_id": "a2", "start_id": start, "action": "configure_schedule",
                   "scope": "lane_1", "cadence": "Hourly"})
            .to_string(),
            Reason::InvalidValue,
            Some("a2"),
        ),
        (
            "mode on a schedule",
            json!({"action_id": "a3", "start_id": start, "action": "configure_schedule",
                   "scope": "lane_1", "cadence": "Daily", "mode": "normal"})
            .to_string(),
            Reason::UnexpectedField,
            Some("a3"),
        ),
        (
            "scope on status",
            json!({"action_id": "a4", "action": "status", "scope": "lane_1"}).to_string(),
            Reason::UnexpectedField,
            Some("a4"),
        ),
    ];
    for (case, line, reason, echoed) in table {
        let refused = parse(line.as_bytes(), &me).expect_err(case);
        assert_eq!(
            (
                refused.outcome,
                refused.reason,
                refused.action_id.as_deref()
            ),
            (Outcome::Refused, Some(reason), echoed),
            "{case}"
        );
        assert_eq!(refused.start_id, me.start_id, "{case}");
    }
    for (case, line) in [
        (
            "status without start_id",
            json!({"action_id": "s", "action": "status"}).to_string(),
        ),
        ("a scan", scan(json!({}))),
        ("a scan of all", scan(json!({"scope": "all"}))),
        ("a Dependency scan", scan(json!({"guard": "dependency"}))),
        ("a database scan", scan(json!({"guard": "database"}))),
        (
            "a schedule with a guard",
            json!({"action_id": "c", "start_id": start, "action": "configure_schedule",
                   "scope": "development", "cadence": "No", "guard": "uv-world-root"})
            .to_string(),
        ),
    ] {
        assert!(parse(line.as_bytes(), &me).is_ok(), "{case}");
    }
}

/// The own environment is the configured root the instance runs from (its
/// `launcher_root`), whatever its spelling; an instance whose launcher is no
/// configured root has none.
#[test]
fn the_own_environment_is_the_root_the_instance_runs_from() {
    let roots = RootSet::new(
        vec![
            (RootKey::Production, r"D:\Gepetto_Prod\current".into()),
            (RootKey::Lane1, r"D:\Gepetto_Os".into()),
            (RootKey::Lane2, r"D:\Gepetto_Os_Worktrees\lane-2".into()),
        ],
        None,
    );
    for (launcher, own) in [
        (r"D:\Gepetto_Prod\current", Some(RootKey::Production)),
        (r"d:/gepetto_os/", Some(RootKey::Lane1)),
        (r"D:\Gepetto_Os_Worktrees\lane-2\", Some(RootKey::Lane2)),
        (r"D:\Gepetto_Os_Worktrees", None),
        (r"D:\Gepetto_Os\os_organism", None),
    ] {
        assert_eq!(
            own_environment(&roots, Path::new(launcher)),
            own,
            "{launcher}"
        );
    }
}

/// A pipe of a fresh name, served without a run loop (every request that
/// passes parsing would wait for one).
fn serve_alone(tag: &str) -> (Server, String, mpsc::Receiver<Job>) {
    let name = format!(
        r"\\.\pipe\epoptis-observer-control-test-{tag}-{}",
        std::process::id()
    );
    let (jobs, receiver) = mpsc::channel(QUEUE);
    let server = Server::start(name.clone(), me(), jobs).expect("pipe created");
    (server, name, receiver)
}

/// The DACL holds exactly the current user and SYSTEM (read and write); the
/// name can be claimed only once; a remote-path open is refused; the framing
/// limits refuse an oversize or incomplete request.
#[test]
fn the_pipe_admits_only_the_current_user_and_system_locally() {
    let (server, name, _jobs) = serve_alone("rights");

    let client = std::fs::OpenOptions::new()
        .access_mode(GENERIC_READ | GENERIC_WRITE | READ_CONTROL)
        .open(&name)
        .expect("the owner opens the pipe");
    let mut expected = PipeSecurity::new().unwrap();
    // SAFETY: `_token_user` holds the TOKEN_USER that PipeSecurity::new read;
    // it outlives this use of its SID.
    let user = unsafe {
        (*expected._token_user.as_ptr().cast::<TOKEN_USER>())
            .User
            .Sid
    };
    let system: PSID = expected._system_sid.as_mut_ptr().cast();
    // SAFETY: buffers of the sizes the calls report; the handle is open.
    let aces = unsafe {
        use std::os::windows::io::AsRawHandle as _;
        let handle = client.as_raw_handle();
        let mut needed = 0u32;
        GetKernelObjectSecurity(
            handle,
            DACL_SECURITY_INFORMATION,
            std::ptr::null_mut(),
            0,
            &mut needed,
        );
        let mut sd = vec![0u64; (needed as usize).div_ceil(8)];
        assert_ne!(
            GetKernelObjectSecurity(
                handle,
                DACL_SECURITY_INFORMATION,
                sd.as_mut_ptr().cast(),
                needed,
                &mut needed
            ),
            0
        );
        let (mut present, mut defaulted) = (0, 0);
        let mut acl: *mut ACL = std::ptr::null_mut();
        assert_ne!(
            GetSecurityDescriptorDacl(
                sd.as_mut_ptr().cast(),
                &mut present,
                &mut acl,
                &mut defaulted
            ),
            0
        );
        assert!(present != 0 && !acl.is_null(), "an explicit DACL");
        let mut aces = Vec::new();
        for index in 0..u32::from((*acl).AceCount) {
            let mut ace: *mut c_void = std::ptr::null_mut();
            assert_ne!(GetAce(acl, index, &mut ace), 0);
            let header = &*ace.cast::<ACE_HEADER>();
            let allowed = &*ace.cast::<ACCESS_ALLOWED_ACE>();
            let sid: PSID = (&raw const allowed.SidStart).cast_mut().cast();
            let who = if EqualSid(sid, user) != 0 {
                "user"
            } else if EqualSid(sid, system) != 0 {
                "system"
            } else {
                "other"
            };
            aces.push((header.AceType, who, allowed.Mask));
        }
        aces
    };
    let rights = FILE_GENERIC_READ | FILE_GENERIC_WRITE;
    assert_eq!(
        aces,
        vec![(0, "user", rights), (0, "system", rights)],
        "ACCESS_ALLOWED only"
    );
    drop(client);

    let (jobs, _receiver) = mpsc::channel(QUEUE);
    assert!(
        Server::start(name.clone(), me(), jobs).is_err(),
        "the name is claimed by its first instance only"
    );

    let remote = name.replacen(r"\\.\", r"\\127.0.0.1\", 1);
    let refused = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(&remote);
    assert!(
        refused.is_err(),
        "a remote client is not admitted: {refused:?}"
    );

    let oversize = "x".repeat(MAX_REQUEST + 10);
    let answer = send_raw(&name, oversize.as_bytes());
    assert_eq!(
        (answer["outcome"].as_str(), answer["reason"].as_str()),
        (Some("REFUSED"), Some("MALFORMED"))
    );
    let started = Instant::now();
    let answer = send_raw(&name, b"{\"action_id\":\"slow\"");
    assert_eq!(
        answer["reason"], "MALFORMED",
        "no line end within the read time"
    );
    assert!(started.elapsed() >= READ_TIME);
    assert!(server.shutdown(Duration::from_secs(5)));
    let gone = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(&name);
    assert_eq!(
        gone.err().and_then(|e| e.raw_os_error()),
        Some(2),
        "the pipe is gone"
    );
}

/// Write `bytes` without a line end, read one answer line.
fn send_raw(name: &str, bytes: &[u8]) -> Value {
    let mut file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(name)
        .unwrap();
    let _ = file.write_all(bytes);
    let mut line = String::new();
    BufReader::new(&file).read_line(&mut line).unwrap();
    serde_json::from_str(&line).unwrap()
}
