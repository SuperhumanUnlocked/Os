# ---
# Header_Standard: "V1.4"
# Title: "Evidence Category Derivation and Observation-Scope Refutation"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.EvidenceCategory"
# FilePath: "Gepetto/E3/quality/tests/test_evidence_category.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Re-derives every Family's master.md 6.7 evidence category from the repository's own entry-point declarations and refuses any declared category that differs; refutes a BOUNDED observation-scope claim whose evidence collects, enumerates or walks the repository."
# DocID: "bl138-ap10-evidence-category-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""The guard that keeps `evidence_category` and `observation_scope` honest.

`master.md` 6.1 requires the evidence category to be **structurally derived and
catalog-validated, never a free-form label**. The catalog declares it, because a
plan must be able to read it without an import graph; this module is what makes
the declaration a measurement. It re-derives all 88 from the repository and
refuses any difference.

6.7 treats observation scope differently, and deliberately: it is **declared**,
and automated detection may only **refute** a claim, never grant one.
Over-declaring `REPO_WIDE` costs an omission and is harmless; under-declaring is
what the detector below catches.
"""

from __future__ import annotations

import ast
import re
import subprocess
from collections import defaultdict, deque
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    EvidenceCategory,
    ExecutionContext,
    ObservationScope,
    PrivilegeLevel,
    representative_catalog,
)
from Gepetto.E3.quality.contracts import selector_path

REPO_ROOT = Path(__file__).resolve().parents[4]

# --------------------------------------------------------------------------- #
# Step 0 -- entry roots, read out of the repository's own declarations.
#
# Nothing is hand-listed. A root is a `-m <module>` / `<module>:app` /
# `from <module>` literal inside a file that launches or drives something: the
# shipped `Gepetto/bin/` wrappers and the runtime's own managed-service table for
# the product side, the gate drivers under `tools/` for the devinfra side.
# --------------------------------------------------------------------------- #
PRODUCT_DECLARERS = ("Gepetto/bin/*", "Gepetto/EC/bootstrap/facts.py",
                     "Gepetto/EC/bootstrap/spawn.py")
DEVINFRA_DECLARERS = ("tools/*.ps1",)
_MODULE_REF = re.compile(r"""(?:-m["']?[,\s]+["']?|from\s+)(Gepetto\.[A-Za-z0-9_.]+)""")
_APP_REF = re.compile(r"""(Gepetto\.[A-Za-z0-9_.]+):app""")


def _git(*arguments: str) -> list[str]:
    completed = subprocess.run(
        ["git", *arguments], cwd=str(REPO_ROOT),
        capture_output=True, text=True, check=True,
    )
    return [
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    ]


def _read(path: str) -> str:
    try:
        return (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@pytest.fixture(scope="module")
def tracked() -> tuple[str, ...]:
    return tuple(_git("ls-files"))


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(ExecutionContext(
        lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py", execution_owner="EX1", serialized=False,
    ))


def _is_test(path: str) -> bool:
    return "/tests/" in path or path.rsplit("/", 1)[-1].startswith("test_")


class _Graph:
    """Import graph over the tracked Python files, relative imports resolved.

    Written here rather than imported from the package because it is a guard,
    not runtime: nothing in a gate may depend on it, and a planner that needed an
    import graph to read a category would defeat the point of declaring one.
    """

    def __init__(self, tracked: tuple[str, ...]) -> None:
        self.files = tuple(
            path for path in tracked
            if path.endswith(".py") and "device_agents/.venv" not in path
        )
        self.fileset = set(self.files)
        self.imports: dict[str, set[str]] = {}
        for path in self.files:
            self.imports[path] = self._targets(path)

    def _path_of(self, module: str) -> str | None:
        direct = "/".join(module.split(".")) + ".py"
        if direct in self.fileset:
            return direct
        package = "/".join(module.split(".")) + "/__init__.py"
        return package if package in self.fileset else None

    def _resolve(self, module: str) -> str | None:
        parts = module.split(".")
        for count in range(len(parts), 0, -1):
            hit = self._path_of(".".join(parts[:count]))
            if hit:
                return hit
        return None

    def _targets(self, path: str) -> set[str]:
        try:
            tree = ast.parse(_read(path))
        except SyntaxError:  # pragma: no cover - a tracked file must parse
            return set()
        module_name = (
            path[: -len("/__init__.py")] if path.endswith("/__init__.py")
            else path[:-3]
        ).replace("/", ".")
        package = (
            module_name if path.endswith("/__init__.py")
            else module_name.rpartition(".")[0]
        )
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("Gepetto"):
                        found.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = package.split(".")
                    up = node.level - 1
                    stem = ".".join(
                        (base[: len(base) - up] if up else base)
                        + ([node.module] if node.module else [])
                    )
                else:
                    stem = node.module or ""
                if not stem.startswith("Gepetto"):
                    continue
                found.add(stem)
                found.update(f"{stem}.{alias.name}" for alias in node.names)
        resolved = {self._resolve(name) for name in found}
        return {hit for hit in resolved if hit and hit != path}

    def closure(self, seeds: set[str], *, skip_tests: bool = True) -> set[str]:
        seen = {seed for seed in seeds if seed}
        queue = deque(seen)
        while queue:
            for target in self.imports.get(queue.popleft(), ()):
                if target in seen or (skip_tests and _is_test(target)):
                    continue
                seen.add(target)
                queue.append(target)
        return seen


@pytest.fixture(scope="module")
def graph(tracked) -> _Graph:
    return _Graph(tracked)


def _entry_roots(patterns: tuple[str, ...]) -> dict[str, list[str]]:
    roots: dict[str, list[str]] = defaultdict(list)
    for pattern in patterns:
        for declarer in _git("ls-files", "--", pattern):
            source = _read(declarer)
            for module in set(_MODULE_REF.findall(source)) | set(_APP_REF.findall(source)):
                roots[module].append(declarer)
    return dict(roots)


@pytest.fixture(scope="module")
def regions(graph: _Graph):
    """(product, devinfra, product_declarers, devinfra_declarers) path sets."""
    def seeds(roots: dict[str, list[str]]) -> set[str]:
        found = set()
        for module in roots:
            hit = graph._path_of(module)
            if hit:
                found.add(hit)
                if hit.endswith("/__init__.py"):
                    main = hit[: -len("__init__.py")] + "__main__.py"
                    if main in graph.fileset:
                        found.add(main)
        return found

    product_roots = _entry_roots(PRODUCT_DECLARERS)
    devinfra_roots = _entry_roots(DEVINFRA_DECLARERS)
    assert product_roots and devinfra_roots, "both entry-root sets must be non-empty"
    return (
        graph.closure(seeds(product_roots)),
        graph.closure(seeds(devinfra_roots)),
        {f for files in product_roots.values() for f in files},
        {f for files in devinfra_roots.values() for f in files},
    )


@pytest.fixture(scope="module")
def role_of(tracked, graph: _Graph, regions):
    """`path -> 'P' | 'D' | 'X'`, the two-stage rule of BL-138 AP-10 WO-1.

    Stage 1 is import reach: a non-test module by its membership in the two
    closures, a test file by the regions its own imports reach, an entry-root
    declarer by the side it declares. Stage 2 is containment: whatever stage 1
    leaves open takes the role of the nearest ancestor directory holding a
    stage-1-classified NON-TEST file. Tests are excluded as containment drivers
    on purpose -- they are evidence, not machinery, and one test importing across
    the boundary would otherwise repaint a whole subsystem.
    """
    product, devinfra, product_declarers, devinfra_declarers = regions

    def stage_one(path: str) -> str | None:
        if path in devinfra_declarers and path in product_declarers:
            return "X"
        if path in devinfra_declarers:
            return "D"
        if path in product_declarers:
            return "P"
        if not path.endswith(".py"):
            return None
        reach = graph.closure({path}, skip_tests=False) if _is_test(path) else {path}
        in_product, in_devinfra = bool(reach & product), bool(reach & devinfra)
        if in_product and in_devinfra:
            return "X"
        return "P" if in_product else "D" if in_devinfra else None

    settled = {path: role for path in tracked if (role := stage_one(path))}
    by_directory: dict[str, set[str]] = defaultdict(set)
    for path, role in settled.items():
        if path.endswith(".py") and _is_test(path):
            continue
        parts = path.split("/")
        for depth in range(len(parts)):
            by_directory["/".join(parts[:depth])].add(role)

    cache: dict[str, str] = {}

    def resolve(path: str) -> str:
        if path in cache:
            return cache[path]
        role = settled.get(path)
        if role is None:
            role = "U"
            parts = path.split("/")
            for depth in range(len(parts) - 1, -1, -1):
                found = by_directory.get("/".join(parts[:depth]))
                if found:
                    role = next(iter(found)) if len(found) == 1 else "X"
                    break
        cache[path] = role
        return role

    return resolve


def _surfaces(family, tracked: tuple[str, ...]) -> set[str]:
    """Trigger paths and member evidence paths, directories expanded.

    `**/<glob>` triggers are excluded, and must be: they are supplemental (see
    `planner._bounds_surface`), so they say what re-runs a Family rather than
    what it maps. Counting them would make `dev.ownership_ratchet` -- whose
    trigger matches every `test_*.py` in the repository -- derive as `cross`
    purely because test modules exist on both sides of the boundary, when what
    it actually proves is a Test Center property about its own oracle.
    """
    found: set[str] = set()
    for trigger in family.triggers:
        if trigger.startswith("**/"):
            continue
        if trigger.endswith("/**"):
            prefix = trigger[:-2]
            hits = [path for path in tracked if path.startswith(prefix)]
            found.update(hits or [trigger[:-3]])
        else:
            found.add(trigger)
    for member in family.members:
        target = selector_path(member.id)
        if target in tracked or (REPO_ROOT / target).is_file():
            # Required new evidence participates before the PL commits it.
            found.add(target)
        else:
            found.update(path for path in tracked if path.startswith(target + "/"))
    return found


DERIVED = {"P": EvidenceCategory.PRODUCT, "D": EvidenceCategory.DEVINFRA}


def _derive(family, tracked, role_of) -> EvidenceCategory:
    roles = {role_of(path) for path in _surfaces(family, tracked)}
    if len(roles) == 1:
        return DERIVED.get(roles.pop(), EvidenceCategory.CROSS)
    return EvidenceCategory.CROSS


class TestEvidenceCategoryIsDerivedNotLabelled:
    """6.1: structurally derived and catalog-validated, never a free-form label.

    The catalog carries the value so a plan can read it in constant time; this is
    what stops that value from becoming an opinion. It re-derives every Family
    from the repository and refuses any difference, in either direction.
    """

    def test_every_declared_category_matches_the_structural_derivation(
        self, catalog, tracked, role_of
    ):
        mismatches = [
            (family.id, family.evidence_category.value, derived.value)
            for family in catalog.families
            if (derived := _derive(family, tracked, role_of)) is not family.evidence_category
        ]
        assert mismatches == [], (
            "declared evidence_category differs from the structural derivation "
            f"for {len(mismatches)} Families: {mismatches}"
        )

    def test_the_derivation_classifies_every_family(self, catalog, tracked, role_of):
        """No Family may be left unclassified: 6.7 has no `unknown`."""
        for family in catalog.families:
            assert isinstance(_derive(family, tracked, role_of), EvidenceCategory)

    def test_the_comparison_would_catch_a_relabelled_family(
        self, catalog, tracked, role_of
    ):
        """The red proof for the derivation, kept rather than performed once.

        A comparison that never differs is indistinguishable from one that
        cannot. Every Family is re-declared as each of the two categories it was
        not derived as, and the check must reject both -- so the guard is proven
        against all 88, not against one sample.
        """
        from dataclasses import replace

        for family in catalog.families:
            derived = _derive(family, tracked, role_of)
            for wrong in set(EvidenceCategory) - {derived}:
                relabelled = replace(
                    family,
                    evidence_category=wrong,
                    # the pairing rule is enforced at construction, so the scope
                    # has to move with the category for the Family to exist at all
                    observation_scope=(
                        ObservationScope.REPO_WIDE
                        if wrong is EvidenceCategory.DEVINFRA
                        else ObservationScope.NOT_ASSESSED
                    ),
                )
                assert _derive(relabelled, tracked, role_of) is not (
                    relabelled.evidence_category
                ), f"{family.id} relabelled {wrong.value} was not caught"

    def test_the_distribution_is_the_measured_one(self, catalog):
        """AP-10 WO-1, re-measured on this tree after WO-C added one Family.

        Not a second source of truth -- the derivation above is -- but a tripwire
        for a change that moves many Families at once, which is what a broken
        entry-root harvest looks like.

        BL-161 AP-1b: devinfra 19 -> 20 for `dev.dev_binary_channel`. The
        derivation classed it `DEVINFRA` independently -- its trigger surface is
        `tools/fetch_dev_binaries.py`, `tools/bin/manifest.toml` and its own
        oracle, none of which any product entry root reaches.

        BL-050 AP-3 WO-3-B2: 61 -> 62 product for
        `ec_profiles.desired_release_convergence`. Combined with
        `ec_mainhost_lifecycle.process_lifecycle_authority`, the live product
        count is 63. The derivation independently classes both PRODUCT. One
        Family moved at a time is what this tripwire is meant to let through;
        the derivation is what proved the category.
        """
        from collections import Counter

        counts = Counter(
            family.evidence_category for family in catalog.families
        )
        assert counts == {
            EvidenceCategory.PRODUCT: 63,
            EvidenceCategory.DEVINFRA: 20,
            EvidenceCategory.CROSS: 13,
        }

    def test_the_entry_roots_are_read_from_the_repository_not_listed_here(self):
        """The one input to the derivation, and it is measured too.

        If either declarer set ever stops naming module entry points the
        derivation silently loses a region and everything drifts toward CROSS --
        fail-closed, but for the wrong reason. This says so instead.
        """
        product = _entry_roots(PRODUCT_DECLARERS)
        devinfra = _entry_roots(DEVINFRA_DECLARERS)
        assert "Gepetto.EC.bootstrap" in product, product
        assert "Gepetto.M2.service" in product, product
        assert "Gepetto.E3.quality.execution" in devinfra, devinfra
        assert "Gepetto.E3.devtools.provenance" in devinfra, devinfra
        assert not set(product) & set(devinfra), "a root cannot declare both sides"

    def test_the_legacy_category_field_is_untouched_and_unrelated(self, catalog):
        """`EvidenceFamily.category` is an older topical slug and stays one.

        Measured at AP-10 WO-1 (F138-12): 84 distinct values over 88 Families,
        equal to the id suffix in 76 of them. The name collision with 6.7's
        `category` is historical; this proves the two never merged.
        """
        legacy = {family.category for family in catalog.families}
        assert len(legacy) > 50, f"only {len(legacy)} distinct legacy categories"
        assert not legacy & {item.value for item in EvidenceCategory}


class TestObservationScopeIsDeclaredAndPaired:
    """6.7: the scope is declared, and only a devinfra Family's scope decides."""

    def test_every_family_declares_a_scope_paired_with_its_category(self, catalog):
        for family in catalog.families:
            devinfra = family.evidence_category is EvidenceCategory.DEVINFRA
            assessed = family.observation_scope is not ObservationScope.NOT_ASSESSED
            assert devinfra == assessed, (
                f"{family.id}: {family.evidence_category.value} paired with "
                f"{family.observation_scope.value}"
            )

    def test_the_assessed_set_is_exactly_the_devinfra_set(self, catalog):
        assessed = {
            family.id for family in catalog.families
            if family.observation_scope is not ObservationScope.NOT_ASSESSED
        }
        devinfra = {
            family.id for family in catalog.families
            if family.evidence_category is EvidenceCategory.DEVINFRA
        }
        assert assessed == devinfra

    def test_the_repo_wide_devinfra_families_are_the_measured_five(self, catalog):
        """AP-10 WO-1 2.2 and WO-C. Named, because each one is a finding.

        Every one of these is `DEVINFRA` by import reach and only refutable by
        what it observes -- which is why 6.7 asks for observation scope and not
        for a dependency graph.
        """
        assert {
            family.id for family in catalog.families
            if family.observation_scope is ObservationScope.REPO_WIDE
        } == {
            # collects `Gepetto` and `git ls-files` the M2, bootstrap and
            # capability prefixes at the live repo root
            "dev.quality_engine_surface",
            # a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`
            "dev.ownership_ratchet",
            # enumerates every tracked file's mode in the live repository
            "dev.worktree_mode_observation",
            # spawns the whole `Gepetto` scope and hashes every live data dir
            "dev.session_write_boundary",
            # AP-2 validated document oracle reads the live catalog and tracked docs.
            "dev.catalog_map_consistency",
        }

    def test_a_bounded_claim_outside_devinfra_is_refused_at_construction(self, catalog):
        from dataclasses import replace

        from Gepetto.E3.quality import ContractError

        product = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.PRODUCT
        )
        with pytest.raises(ContractError, match="must declare 'not_assessed'"):
            replace(product, observation_scope=ObservationScope.BOUNDED)

    def test_a_devinfra_family_may_not_leave_its_scope_unassessed(self, catalog):
        from dataclasses import replace

        from Gepetto.E3.quality import ContractError

        devinfra = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.DEVINFRA
        )
        with pytest.raises(ContractError, match="must declare an observation scope"):
            replace(devinfra, observation_scope=ObservationScope.NOT_ASSESSED)


# --------------------------------------------------------------------------- #
# The refuting detector.
#
# Patterns are deliberately narrow: each one is a way of reading the repository
# itself, not merely of touching the filesystem. A `parents[4]` that resolves
# `tools/lane-exec.ps1` is not repo-wide observation and must not be flagged, or
# the detector would refute all fourteen BOUNDED claims and be useless. What is
# flagged is collection over a scope the family does not own, enumeration of
# tracked files, and recursive walking.
# --------------------------------------------------------------------------- #
REPO_WIDE_PATTERNS: dict[str, re.Pattern[str]] = {
    # drives pytest over a scope wider than a single named file
    "COLLECT": re.compile(
        r"--collect-only|_FULL_PYTEST_SCOPE|\bGATE_SCOPE\b|\bpytest\.main\("
    ),
    # enumerates what the repository tracks
    "GITLS": re.compile(r"ls-files"),
    # walks a tree rather than listing one directory
    "WALK": re.compile(r"\.rglob\(|os\.walk\(|\.glob\(\s*[\"']\*\*"),
}


def _observation_universe(family, graph: _Graph, tracked: tuple[str, ...]) -> set[str]:
    """What a Family's oracle actually reads through.

    Its own evidence files, plus every module they import that lives in a
    `tests/` directory -- a helper's reach is the oracle's reach -- plus the
    `conftest.py` on each evidence file's path. Library modules under
    `Gepetto/E3/quality/` are NOT scanned: they are the subject under test, and
    their internal path and subprocess code runs only where a test points it.
    """
    evidence: set[str] = set()
    for member in family.members:
        target = selector_path(member.id)
        if target in tracked:
            evidence.add(target)
        else:
            evidence.update(
                path for path in tracked
                if path.startswith(target + "/") and path.endswith(".py")
            )
    universe = set(evidence)
    queue = list(evidence)
    while queue:
        for imported in graph.imports.get(queue.pop(), ()):
            if imported in universe or not _is_test(imported):
                continue
            universe.add(imported)
            queue.append(imported)
    for path in evidence:
        parts = path.split("/")
        for depth in range(len(parts), 0, -1):
            conftest = "/".join(parts[: depth - 1] + ["conftest.py"])
            if conftest in tracked:
                universe.add(conftest)
    return universe


def refute(family, graph: _Graph, tracked: tuple[str, ...], read=_read) -> list[str]:
    """Evidence that a Family's oracle reads the whole repository.

    Returns `file:line` hits. An empty list is NOT a proof of boundedness -- 6.7
    says detection may refute a declaration and never grant one -- so nothing in
    this module ever promotes a `REPO_WIDE` declaration to `BOUNDED`.
    """
    hits: list[str] = []
    for path in sorted(_observation_universe(family, graph, tracked)):
        for number, line in enumerate(read(path).splitlines(), 1):
            for name, pattern in REPO_WIDE_PATTERNS.items():
                if pattern.search(line):
                    hits.append(f"{name} {path}:{number} {line.strip()[:80]}")
    return hits


class TestObservationScopeRefutation:
    def test_no_bounded_declaration_can_be_refuted(self, catalog, graph, tracked):
        """The live assertion. A Family that starts collecting or enumerating
        the repository fails here until its declaration is corrected."""
        refuted = {
            family.id: refute(family, graph, tracked)[:4]
            for family in catalog.families
            if family.observation_scope is ObservationScope.BOUNDED
        }
        offenders = {fid: hits for fid, hits in refuted.items() if hits}
        assert offenders == {}, (
            "these Families declare a BOUNDED observation scope and their own "
            f"evidence reads the repository: {offenders}"
        )

    def test_the_detector_refutes_an_injected_repo_wide_read(
        self, catalog, graph, tracked
    ):
        """The red proof, kept rather than performed once.

        A detector that never fires is indistinguishable from one that cannot.
        This injects a repo-wide read into a BOUNDED Family's own evidence,
        through the source reader rather than the file, and asserts the detector
        refutes exactly that Family -- and that the same Family passes with the
        real reader, so the injection is provably what caused the red.
        """
        family = catalog.family("dev.basetemp_privilege_isolation")
        assert family.observation_scope is ObservationScope.BOUNDED
        assert refute(family, graph, tracked) == []

        target = selector_path(family.members[0].id)

        def injected(path: str) -> str:
            if path == target:
                return 'subprocess.run(["git", "ls-files"], cwd=REPO_ROOT)\n'
            return _read(path)

        hits = refute(family, graph, tracked, read=injected)
        assert hits, "the detector did not notice an injected repository read"
        assert any(hit.startswith("GITLS") for hit in hits), hits
        assert refute(family, graph, tracked) == [], (
            "the injection leaked out of the test"
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ('subprocess.run([sys.executable, "-m", "pytest", "--collect-only"])', "COLLECT"),
            ("from Gepetto.E3.quality.execution import _FULL_PYTEST_SCOPE", "COLLECT"),
            ('GATE_SCOPE = ("Gepetto",)', "COLLECT"),
            ('subprocess.run(["git", "ls-files", "--", prefix])', "GITLS"),
            ("for path in root.rglob('*'):", "WALK"),
            ("for _, _, names in os.walk(REPO_ROOT):", "WALK"),
            ('paths = base.glob("**/*.py")', "WALK"),
        ],
    )
    def test_each_pattern_fires_on_the_shape_it_names(self, source, expected):
        fired = {
            name for name, pattern in REPO_WIDE_PATTERNS.items()
            if pattern.search(source)
        }
        assert expected in fired, (source, fired)

    @pytest.mark.parametrize(
        "source",
        [
            # a single directory listing is not a repository walk
            'for path in (REPO_ROOT / QUALITY_DIR).glob("*.py"):',
            # resolving one tool path from __file__ is not observation
            'TOOL = Path(__file__).resolve().parents[4] / "tools" / "lane-exec.ps1"',
            # a git call that is not an enumeration
            'subprocess.run(["git", "-C", str(root), "commit", "-m", "x"])',
            # building a disposable universe under tmp_path
            "repo = drill_harness.universe(tmp_path)",
        ],
    )
    def test_the_detector_does_not_fire_on_scoped_reads(self, source):
        """The other half. A detector that flagged these would refute all
        fourteen BOUNDED claims and force the catalog to declare a boundedness it
        can never demonstrate."""
        assert not any(
            pattern.search(source) for pattern in REPO_WIDE_PATTERNS.values()
        ), source

    def test_every_repo_wide_declaration_is_one_the_detector_can_see(
        self, catalog, graph, tracked
    ):
        """Not a requirement of 6.7 -- detection may never grant a declaration --
        but a useful measurement: all four REPO_WIDE Families are ones the
        detector would have caught had they claimed BOUNDED. If one ever is not,
        it was declared on a judgement the detector cannot check, and that is
        worth knowing rather than assuming.
        """
        invisible = sorted(
            family.id for family in catalog.families
            if family.observation_scope is ObservationScope.REPO_WIDE
            and not refute(family, graph, tracked)
        )
        assert invisible == [], (
            f"declared REPO_WIDE but the detector sees nothing: {invisible}"
        )
