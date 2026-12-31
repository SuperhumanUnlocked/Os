//! The real lane command and the real Python adapter package in a fixture
//! tree. Everything written lies in the fixture; the interpreter is a copy of
//! this lane's own `.venv` launcher and settings, beside its `ty.exe`.

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

const LANE_COMMAND: &str = r"os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1";
const PACKAGE: &str = r"os_organism\Epoptis\language_adapters\python";

/// The checkout these tests are built from.
pub fn own_root() -> PathBuf {
    let crate_dir = Path::new(env!("CARGO_MANIFEST_DIR"));
    crate_dir.ancestors().nth(3).unwrap().to_path_buf()
}

/// Give the tree at `root` the lane command, the adapter package and an
/// interpreter. `hook` runs before the adapter answers a job, never when it
/// is asked for its version.
pub fn furnish(root: &Path, hook: &str) {
    let own = own_root();
    let package = format!(r"{PACKAGE}\adapter.json");
    for file in [
        LANE_COMMAND,
        &package,
        r".venv\pyvenv.cfg",
        r".venv\Scripts\python.exe",
        r".venv\Scripts\ty.exe",
    ] {
        std::fs::create_dir_all(root.join(file).parent().unwrap()).unwrap();
        std::fs::copy(own.join(file), root.join(file)).unwrap();
    }
    std::fs::create_dir_all(root.join(r".venv\Lib\site-packages")).unwrap();
    let entry = std::fs::read_to_string(own.join(PACKAGE).join("adapter.py")).unwrap();
    let main = "if __name__ == \"__main__\":\n";
    assert_eq!(entry.matches(main).count(), 1);
    let hooked = format!("{main}    if sys.argv[1] != \"--version\":\n        {hook}\n");
    let text = entry.replace(main, if hook.is_empty() { main } else { &hooked });
    std::fs::write(root.join(PACKAGE).join("adapter.py"), text).unwrap();
}

/// Replace `from` by `to` in both files of the package.
#[allow(dead_code, reason = "not every user of this file changes the package")]
pub fn revise(root: &Path, changes: [(&str, &str, &str); 2]) {
    for (file, from, to) in changes {
        let path = root.join(PACKAGE).join(file);
        let text = std::fs::read_to_string(&path).unwrap();
        assert_eq!(text.matches(from).count(), 1, "{file}: {from}");
        std::fs::write(path, text.replace(from, to)).unwrap();
    }
}

/// Run the lane command of the tree at `root`.
pub fn lane_command(root: &Path, arguments: &[&str], path: Option<&Path>) -> Output {
    let mut command = Command::new("pwsh");
    command
        .args(["-NoProfile", "-NonInteractive", "-File"])
        .arg(root.join(LANE_COMMAND))
        .args(arguments);
    if let Some(first) = path {
        let known = std::env::var_os("PATH").unwrap();
        let paths = [first.to_path_buf()]
            .into_iter()
            .chain(std::env::split_paths(&known));
        command.env("PATH", std::env::join_paths(paths).unwrap());
    }
    command.output().unwrap()
}

/// Stage the adapters of the lane at `root` for the machine file `config`.
pub fn stage(root: &Path, config: &Path) {
    let config = config.to_str().unwrap();
    let output = lane_command(root, &["stage-adapters", "-Config", config], None);
    assert!(output.status.success(), "{output:?}");
}
