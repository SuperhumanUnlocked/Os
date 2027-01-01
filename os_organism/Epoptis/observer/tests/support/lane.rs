//! The real lane command, the real Python adapter package and a small one for
//! the pinned PowerShell host in a fixture tree. Everything written lies in the fixture; the interpreter is a copy of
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

const SCRIPTS: &str = r"os_organism\Epoptis\language_adapters\powershell";
const HOST_PIN: &str = r"os_organism\Epoptis\language_adapters\powershell-host.json";

/// A package for the pinned PowerShell host that finds nothing in any file.
/// It uses a command of a module, as a real one does, of the host's alone.
const SCRIPT: &str = r#"$env:PSModulePath = "$PSHOME\Modules"
$own = [ordered]@{
    id = 'powershell'; version = '1'; protocol_version = 4
    host = [ordered]@{ id = 'powershell'; version = "$($PSVersionTable.PSVersion)" }
}
$null = Get-FileHash -LiteralPath $PSCommandPath
if ($args[0] -eq '--version') { $own | ConvertTo-Json -Compress; exit 0 }
$ErrorActionPreference = 'Stop'
$job = [System.IO.File]::ReadAllText($args[0]) | ConvertFrom-Json -AsHashtable
if ($job.host.kind -cne 'PINNED' -or $job.host.version -cne $own.host.version -or $null -ne $job.tool) { throw 'another job' }
$content = [System.IO.File]::ReadAllBytes($job.sources)
$own.request_id = $job.request_id
$own.candidate = $job.candidate
$own.results = @(foreach ($entry in $job.entries | Where-Object { $_.context }) {
    $bytes = [byte[]]::new($entry.at[1])
    [System.Array]::Copy($content, $entry.at[0], $bytes, 0, $bytes.Length)
    $digest = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
    @{ path = $entry.path; sha256 = "sha256:$digest"; reference_origins = @()
       facts = @{ edges = @(); evidence = @(); gaps = @(); nodes = @() } }
})
$own.definitions = @()
$own.measured = @{ read_ms = 0; analysis_ms = 0 }
$answer = [System.Text.Encoding]::UTF8.GetBytes(($own | ConvertTo-Json -Depth 9 -Compress))
$stdout = [Console]::OpenStandardOutput()
$stdout.Write($answer, 0, $answer.Length)
"#;

/// Give the tree at `root` that package and the product's pin of its host,
/// which names `mirror` in the place of the network. `hook` runs first.
#[allow(dead_code, reason = "not every user of this file has a pinned host")]
pub fn furnish_scripts(root: &Path, mirror: &Path, hook: &str) {
    let package = root.join(SCRIPTS);
    std::fs::create_dir_all(&package).unwrap();
    std::fs::write(
        package.join("adapter.json"),
        r#"{"schema_version": 3, "id": "powershell", "version": "1", "languages": ["PowerShell"],
 "analysis_levels": ["L1"], "relations": ["IMPORTS"], "executable": "adapter.ps1",
 "protocol_version": 4, "host": {"kind": "PINNED", "id": "powershell"}}"#,
    )
    .unwrap();
    std::fs::write(package.join("adapter.ps1"), format!("{hook}\n{SCRIPT}")).unwrap();
    let pin = std::fs::read_to_string(own_root().join(HOST_PIN)).unwrap();
    let url = pin.split('"').find(|part| part.ends_with(".zip")).unwrap();
    let offline = format!("file:///{}", mirror.display()).replace('\\', "/");
    std::fs::write(root.join(HOST_PIN), pin.replace(url, &offline)).unwrap();
}

/// Put the pinned ZIP at `place`. It comes from the cache of the machine-local
/// root beside this checkout, the one the lane command fills: no test fetches
/// it.
#[allow(dead_code, reason = "not every user of this file has a pinned host")]
pub fn supply_host(place: &Path) {
    let pin = std::fs::read_to_string(own_root().join(HOST_PIN)).unwrap();
    let url = pin.split('"').find(|part| part.ends_with(".zip")).unwrap();
    let cache = own_root().with_file_name(r"Local\epoptis-observer\cache");
    let known = cache.join(url.rsplit('/').next().unwrap());
    assert!(known.is_file(), "{} is missing: {url}", known.display());
    std::fs::create_dir_all(place.parent().unwrap()).unwrap();
    if std::fs::hard_link(&known, place).is_err() {
        std::fs::copy(&known, place).unwrap();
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
