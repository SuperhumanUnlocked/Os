//! What the Guard reads of an installed environment, over file trees that
//! nothing ever starts.

use super::*;
use crate::source_reporting::analysis::environment::{Provider, World};

pub(super) const PYTHON: &str = "3.14.10";

pub(super) fn put(base: &Path, files: &[(&str, &str)]) {
    for (path, text) in files {
        let path = base.join(path);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }
}

/// The dependency inputs of a project that needs `httpx2`.
pub(super) const INPUTS: [(&str, &str); 3] = [
    ("pyproject.toml", "[project]\nname = \"fixture\"\n"),
    (
        "uv.lock",
        "version = 1\n\n[[package]]\nname = \"httpx2\"\nversion = \"1.0\"\n",
    ),
    (".python-version", "3.14.10"),
];

/// Install `project` with a base interpreter of its own at `base`.
pub(super) fn install(project: &Path, base: &Path) {
    put(project, &INPUTS);
    put(
        base,
        &[
            ("python.exe", "python"),
            ("python314.dll", "library"),
            ("DLLs/_ssl.pyd", ""),
            ("Lib/json/__init__.py", ""),
            ("Lib/json/decoder.py", ""),
            ("Lib/os.py", ""),
            ("Lib/site-packages/pip/__init__.py", ""),
        ],
    );
    let settings = format!(
        "home = {}\nversion_info = {PYTHON}\ninclude-system-site-packages = false\n",
        base.display()
    );
    put(
        &project.join(".venv"),
        &[
            ("pyvenv.cfg", &settings),
            ("Scripts/python.exe", "launcher"),
        ],
    );
    put(
        &site(project),
        &[
            ("httpx2/__init__.py", "from .api import get\n"),
            ("httpx2/__init__.pyi", "def get() -> int: ...\n"),
            ("httpx2/py.typed", ""),
            ("httpx2/fast.cp314-win_amd64.pyd", ""),
            ("httpx2/data.json", "{}"),
            (
                "httpx2-1.0.dist-info/RECORD",
                "httpx2/__init__.pyi,sha256=x,1\n",
            ),
            ("space/one.py", ""),
            ("typed/__init__.pyi", ""),
        ],
    );
}

pub(super) fn site(project: &Path) -> PathBuf {
    project.join(r".venv\Lib\site-packages")
}

struct Fixture {
    base: tempfile::TempDir,
}

impl Fixture {
    fn new() -> Self {
        let base = tempfile::tempdir().unwrap();
        install(&base.path().join("project"), &base.path().join("python"));
        Self { base }
    }

    fn project(&self) -> PathBuf {
        self.base.path().join("project")
    }

    /// The world as a candidate with [`INPUTS`] sees it.
    fn world(&self) -> World {
        let watch = Watch {
            cancelled: &NEVER,
            end: Instant::now() + Duration::from_secs(60),
            limits: Limits::RULED,
        };
        let wanted = INPUTS.map(|(_, text)| Some(text.as_bytes().to_vec()));
        World::read("Device", &self.project(), &wanted, &watch).unwrap()
    }
}

#[test]
fn a_world_provides_what_its_lookup_order_says() {
    let fixture = Fixture::new();
    put(
        &site(&fixture.project()),
        &[
            ("extra.pth", "# a comment\nadded\nnot there\n"),
            ("added/late.py", ""),
            // The library comes first.
            ("json/__init__.py", ""),
        ],
    );
    let world = fixture.world();
    assert_eq!((&world.missing, &world.undecided), (&None, &None));
    let roots: Vec<&str> = world.roots.iter().map(|root| &root.name[..]).collect();
    assert_eq!(
        roots,
        [
            "DLLs",
            "Lib",
            "base",
            "environment",
            "site-packages",
            "site-packages/added"
        ]
    );
    let file = |root: &'static str, path: &str| {
        Ok(Provider::File {
            root,
            path: path.into(),
        })
    };
    let unknown = |why: &str| Err(why.to_string());
    for (module, expected) in [
        ("sys", Ok(Provider::Builtin)),
        ("_ssl", file("DLLs", "_ssl.pyd")),
        ("json.decoder", file("Lib", "json/decoder.py")),
        ("httpx2", file("site-packages", "httpx2/__init__.py")),
        ("httpx2.fast", file("site-packages", "httpx2/fast.pyd")),
        ("late", file("site-packages/added", "late.py")),
        ("httpx2.gone", unknown("its package has no such file")),
        ("os.path", unknown("its package has no such file")),
        ("typed", unknown("only a stub, which proves no module")),
        (
            "space.one",
            unknown("no module of the environment has this name"),
        ),
        ("pip", unknown("no module of the environment has this name")),
        (
            "gone",
            unknown("no module of the environment has this name"),
        ),
    ] {
        assert_eq!(world.provider(module), expected, "{module}");
    }
}

/// The lock and the RECORD stay as they are in every step.
#[test]
fn a_world_is_what_its_files_are() {
    let fixture = Fixture::new();
    let first = fixture.world().identity;
    let packages = site(&fixture.project());
    put(&packages, &[("httpx2/data.json", "[]")]);
    put(&packages, &[("httpx2/__pycache__/api.pyc", "")]);
    assert_eq!(fixture.world().identity, first, "neither is looked at");
    let mut known = vec![first];
    for (path, text) in [
        ("httpx2/__init__.pyi", "def get() -> str: ...\n"),
        ("httpx2/__init__.py", "get = 1\n"),
        ("httpx2/new.py", ""),
        ("extra.pth", "added\n"),
        ("httpx2/late.pyd", ""),
    ] {
        put(&packages, &[(path, text)]);
        let now = fixture.world().identity;
        assert!(!known.contains(&now), "{path}");
        known.push(now);
    }
    put(fixture.base.path(), &[("python/python314.dll", "patched")]);
    assert!(!known.contains(&fixture.world().identity), "interpreter");

    // Another place is no other world.
    let (one, two) = (Fixture::new(), Fixture::new());
    assert_eq!(one.world().identity, two.world().identity);
}

#[test]
fn a_world_that_does_not_fit_or_does_not_decide_shows_no_origin() {
    type Change = fn(&Path);
    let missing: [(&str, Change, &str); 8] = [
        (
            "no environment",
            |base| std::fs::remove_dir_all(base.join(r"project\.venv")).unwrap(),
            "it is not installed",
        ),
        (
            "another lock",
            |base| put(base, &[("project/uv.lock", "version = 2\n")]),
            "its uv.lock is not the candidate's",
        ),
        (
            "another version of a package",
            |base| {
                let site = site(&base.join("project"));
                let old = site.join("httpx2-1.0.dist-info");
                std::fs::rename(old, site.join("httpx2-1.1.dist-info")).unwrap();
            },
            "it has httpx2-1.1.dist-info, which its uv.lock does not",
        ),
        (
            "another interpreter",
            |base| {
                let file = base.join(r"project\.venv\pyvenv.cfg");
                let text = std::fs::read_to_string(&file).unwrap();
                std::fs::write(file, text.replace(PYTHON, "3.14.9")).unwrap();
            },
            "it has Python 3.14.9, not 3.14.10",
        ),
        (
            "no base",
            |base| std::fs::remove_dir_all(base.join("python")).unwrap(),
            "its base interpreter is missing",
        ),
        (
            "no launcher",
            |base| std::fs::remove_file(base.join(r"project\.venv\Scripts\python.exe")).unwrap(),
            "its launcher is unreadable",
        ),
        (
            "a link to another environment",
            |base| {
                let own = base.join(r"project\.venv");
                std::fs::rename(&own, base.join("other")).unwrap();
                junction(&own, &base.join("other"));
            },
            "it is reached through a link",
        ),
        (
            "linked packages",
            |base| {
                let own = site(&base.join("project"));
                std::fs::rename(&own, base.join("other")).unwrap();
                junction(&own, &base.join("other"));
            },
            "site-packages is reached through a link",
        ),
    ];
    for (name, change, why) in missing {
        let fixture = Fixture::new();
        change(fixture.base.path());
        let world = fixture.world();
        assert_eq!(world.missing.as_deref(), Some(why), "{name}");
        assert!(world.roots.is_empty(), "{name}");
        assert!(world.provider("sys").is_err(), "{name}");
    }
    let undecided: [(&str, Change, &str); 6] = [
        (
            "a hook",
            |base| put(&site(&base.join("project")), &[("a.pth", "import os\n")]),
            "a.pth runs code",
        ),
        (
            "a directory outside",
            |base| put(&site(&base.join("project")), &[("a.pth", "..\\other\n")]),
            "a.pth names a directory outside",
        ),
        (
            "a customization",
            |base| put(&site(&base.join("project")), &[("sitecustomize.py", "")]),
            "site-packages/sitecustomize runs before every program",
        ),
        (
            "a library archive",
            |base| put(base, &[("python/python314.zip", "")]),
            "its base interpreter has python314.zip",
        ),
        (
            "a linked package",
            |base| {
                put(base, &[("other/__init__.py", "")]);
                let link = site(&base.join("project")).join("linked");
                junction(&link, &base.join("other"));
            },
            "site-packages/linked is a link",
        ),
        (
            "the packages of the base",
            |base| {
                let file = base.join(r"project\.venv\pyvenv.cfg");
                let text = std::fs::read_to_string(&file).unwrap();
                std::fs::write(file, text.replace("= false", "= true")).unwrap();
            },
            "it can include the packages of its base interpreter",
        ),
    ];
    for (name, change, why) in undecided {
        let fixture = Fixture::new();
        change(fixture.base.path());
        let world = fixture.world();
        assert_eq!(world.missing, None, "{name}");
        assert_eq!(world.undecided.as_deref(), Some(why), "{name}");
        assert!(world.holds("site-packages", "httpx2/__init__.py"), "{name}");
        assert!(!world.holds("site-packages", "linked/__init__.py"));
        let origin = world.provider("httpx2");
        assert_eq!(origin, Err(format!("the Device environment: {why}")));
    }
}

fn junction(link: &Path, target: &Path) {
    let made = Command::new("cmd")
        .args(["/d", "/c", "mklink", "/J"])
        .args([link, target])
        .stdout(Stdio::null())
        .status()
        .unwrap();
    assert!(made.success());
}
