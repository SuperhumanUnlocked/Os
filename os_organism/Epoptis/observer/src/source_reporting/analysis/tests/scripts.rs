//! Evidence case C26: which function a PowerShell command calls, by the real
//! adapter on the real pinned host, through the Guard.

use super::external::lane;
use super::pinned::Hosted;
use super::*;

/// Two functions of one name in files that do not know each other; a caller of
/// one of them, with text before the call that UTF-16 and UTF-8 count
/// differently; both files at once; names a function's own scope, a caller's
/// scope or an alias decides; and definitions that are made under a condition.
const SCRIPTS: &[(&str, &str)] = &[
    (
        "s/lib.ps1",
        "function Stop-Refused { exit 1 }\nfunction Assert-It { Stop-Refused }\n",
    ),
    (
        "s/other/far.ps1",
        "function Stop-Refused { exit 2 }\nStop-Refused\n",
    ),
    (
        "s/user.ps1",
        ". (Join-Path $PSScriptRoot 'lib.ps1')\n'é😀'; stop-refused\nif ($x) { & $x }\n",
    ),
    (
        "s/both.ps1",
        ". \"$PSScriptRoot/lib.ps1\"\n. $PSScriptRoot\\other\\far.ps1\nStop-Refused\n\
         function Ask { Stop-Refused }\n",
    ),
    (
        "s/scopes.ps1",
        "function Show { }\nfunction Use { Show }\n\
         function Shade { function Show { }; Use; Show }\nfunction rd { }\nrd\nLate\n\
         function Late { }\n",
    ),
    (
        "s/computed.ps1",
        "function Known { }\nKnown\n. $tools\nKnown\nRead-It\n",
    ),
    (
        "s/when.ps1",
        "if ($x) { function When { }; When }\nWhen\nif ($x) { . $PSScriptRoot/lib.ps1 }\n\
         Assert-It\nif ($x) { When }\n",
    ),
    ("s/using.ps1", "# first\nusing module Os\nfunction No { }\n"),
    ("s/load.ps1", "using <# a #> assembly 'os.dll'\n"),
    ("s/state.ps1", "Configuration Os\n{ Node n { } }\n"),
    ("s/named.ps1", "configuration \"$('a b')\" { Node n { } }\n"),
    ("s/broken.ps1", "function Open {\n"),
    (
        "s/needs.ps1",
        ". $PSScriptRoot/broken.ps1\nOpen\n. ./lib.ps1\n",
    ),
];

const NOWHERE: &str = "no function in scope here has this name";
const DEPENDS: &str = "it depends on a dot-source that is not resolved";
const COMPUTED: &str = "the path of the dot-source is computed";
const SEVERAL: &str =
    "more than one definition is in scope, and the source does not decide which one runs";
const CONDITIONAL: &str = "its definition is conditional and may not be in effect here";
const LOADING: &str = "not parsed: it may load a module, an assembly or a configuration";

/// Everything the block of `path` says but its definitions, one line each:
/// links as `line:column-column source > target`, gaps with their reason.
fn said(result: &AnalysisResult, path: &str) -> Vec<String> {
    let facts = &block(result, path).facts;
    let place = |span: &Span| {
        let Span {
            start_line,
            start_column,
            end_line,
            end_column,
        } = span;
        assert_eq!(start_line, end_line, "one line in these files");
        format!("{start_line}:{start_column}-{end_column}")
    };
    let short = |key: &str| key.replace("Os:s/", "");
    let links = (facts.edges.iter())
        .filter(|edge| edge.relation != Relation::Defines)
        .map(|edge| {
            let at = place(&facts.evidence[edge.evidence[0] as usize].span);
            let under = edge.conditions.join(", ");
            let [source, target] = [&edge.source, &edge.target].map(|key| short(key));
            format!("{at} {source} > {target} {under}")
        });
    let gaps = facts.gaps.iter().map(|gap| {
        let at = gap.span.as_ref().map(place).unwrap();
        let candidates: Vec<String> = gap.candidates.iter().map(|key| short(key)).collect();
        format!("{at} {}: {}", gap.detail, candidates.join(", "))
    });
    let mut said: Vec<String> = links.chain(gaps).map(|line| line.trim().into()).collect();
    said.sort();
    said
}

#[test]
fn a_call_ends_at_the_function_in_scope_or_stays_open() {
    let hosted = Hosted::new();
    lane::supply_host(&hosted.cached);
    let (code, answer) = hosted.stage();
    assert_eq!(code, Some(0), "{answer}");
    hosted.lab.rig.commit(SCRIPTS);
    let ask = || {
        let scope = json!({"kind": "paths", "paths": ["s/"]});
        let request = analyze(
            commit(&hosted.lab.head()),
            json!({"depth": "L4", "delivery": "FULL", "scope": scope}),
        );
        let context = hosted.lab.context("lane_1", &NEVER);
        run(&context, request.to_string().as_bytes()).unwrap()
    };
    let first = ask();
    assert_eq!(codes(&first), [], "{:?}", first.gaps);
    assert!(blocks(&first).iter().all(|b| b.depth == Some(Depth::L4)));
    let [run] = &first.metrics.adapters[..] else {
        panic!("{:?}", first.metrics)
    };
    assert_eq!((&run.id[..], run.processes), ("powershell", 1));

    let expect = |result: &AnalysisResult, path: &str, mut lines: Vec<String>| {
        lines.sort();
        assert_eq!(said(result, path), lines, "{path}");
    };
    let line = |text: &str| text.to_string();
    expect(
        &first,
        "s/lib.ps1",
        vec![line("2:22-34 lib.ps1#Assert-It > lib.ps1#Stop-Refused")],
    );
    expect(
        &first,
        "s/other/far.ps1",
        vec![line("2:1-13 other/far.ps1 > other/far.ps1#Stop-Refused")],
    );
    expect(
        &first,
        "s/user.ps1",
        vec![
            line("1:3-38 user.ps1 > lib.ps1"),
            format!("1:4-13 {NOWHERE}:"),
            // Two quotes, two bytes of é, four of the emoji, `; `.
            line("2:11-23 user.ps1 > lib.ps1#Stop-Refused"),
            line("3:13-15 the command has no static name:"),
        ],
    );
    expect(
        &first,
        "s/both.ps1",
        vec![
            line("1:3-26 both.ps1 > lib.ps1"),
            line("2:3-30 both.ps1 > other/far.ps1"),
            // The last one, as nothing comes between.
            line("3:1-13 both.ps1 > other/far.ps1#Stop-Refused"),
            format!("4:16-28 {SEVERAL}: lib.ps1#Stop-Refused, other/far.ps1#Stop-Refused"),
        ],
    );
    expect(
        &first,
        "s/scopes.ps1",
        vec![
            format!("2:16-20 {SEVERAL}: scopes.ps1#Shade.Show, scopes.ps1#Show"),
            line("3:27-31 scopes.ps1#Shade > scopes.ps1#Shade.Show"),
            line("3:37-40 scopes.ps1#Shade > scopes.ps1#Use"),
            line("3:42-46 scopes.ps1#Shade > scopes.ps1#Shade.Show"),
            line(
                "5:1-3 PowerShell has an alias of this name, which comes before a function: \
                 scopes.ps1#rd",
            ),
            format!("6:1-5 {NOWHERE}:"),
        ],
    );
    expect(
        &first,
        "s/computed.ps1",
        vec![
            line("2:1-6 computed.ps1 > computed.ps1#Known"),
            format!("3:3-9 {COMPUTED}:"),
            format!("4:1-6 {DEPENDS}: computed.ps1#Known"),
            format!("5:1-8 {DEPENDS}:"),
        ],
    );
    expect(
        &first,
        "s/needs.ps1",
        vec![
            line("1:3-27 needs.ps1 > broken.ps1"),
            format!("2:1-5 {DEPENDS}:"),
            format!("3:3-12 {COMPUTED}:"),
        ],
    );

    // Only the call in the block of the definition is certain to have it: the
    // same words in another `if` can have another answer.
    expect(
        &first,
        "s/when.ps1",
        vec![
            line("1:30-34 when.ps1 > when.ps1#When if ($x)"),
            line("2:1-5 when.ps1 > when.ps1#When definition under: if ($x)"),
            format!("2:1-5 {CONDITIONAL}:"),
            line("3:13-34 when.ps1 > lib.ps1 if ($x)"),
            line("4:1-10 when.ps1 > lib.ps1#Assert-It definition under: if ($x)"),
            format!("4:1-10 {CONDITIONAL}:"),
            line("5:11-15 when.ps1 > when.ps1#When if ($x), definition under: if ($x)"),
            format!("5:11-15 {CONDITIONAL}:"),
        ],
    );
    let open = &block(&first, "s/when.ps1").facts.gaps;
    assert!(open.iter().all(|gap| gap.code == GapCode::PartialTarget));

    // What could load code is not parsed: not even its other lines are facts.
    for (path, at) in [
        ("s/using.ps1", (2, 1, 2, 13)),
        ("s/load.ps1", (1, 1, 1, 23)),
        ("s/state.ps1", (1, 1, 2, 2)),
        ("s/named.ps1", (1, 1, 1, 27)),
        ("s/broken.ps1", (1, 15, 1, 16)),
    ] {
        let facts = &block(&first, path).facts;
        let [gap] = &facts.gaps[..] else {
            panic!("{path}: {facts:?}")
        };
        let span = gap.span.unwrap();
        let place = (
            span.start_line,
            span.start_column,
            span.end_line,
            span.end_column,
        );
        assert_eq!((gap.code, place), (GapCode::ParseFailed, at), "{path}");
        assert_eq!(gap.detail == LOADING, path != "s/broken.ps1", "{path}");
        assert!(facts.edges.is_empty() && facts.nodes.len() == 1, "{path}");
    }

    let again = ask();
    assert_eq!(again.metrics.adapter_starts, 0);
    assert_eq!(again.result_id, first.result_id);

    // The user's bytes are the same; what it calls is gone.
    let lib = "function Assert-It { }\n";
    hosted.lab.rig.commit(&[("s/lib.ps1", lib)]);
    let moved = ask();
    assert_eq!(moved.metrics.adapter_starts, 1);
    let user = contexts_3b::change(&moved, "PowerShell", "s/user.ps1");
    assert_eq!(user.aspects, [contract::Aspect::Facts]);
    let open = format!("2:11-23 {NOWHERE}:");
    assert!(said(&moved, "s/user.ps1").contains(&open));
}
