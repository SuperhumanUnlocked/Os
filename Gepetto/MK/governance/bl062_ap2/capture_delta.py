# ---
# Header_Standard: "V1.4"
# Title: "BL-062 AP-2 Live-Delta Capture + Apply"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Bl062Ap2"
# FilePath: "Gepetto/MK/governance/bl062_ap2/capture_delta.py"
# Layer: "Infrastructure"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   One-shot operational tooling for BL-062 AP-2 Path X. Captures the
#   deployment-local governance delta that the git-tracked reconstruct chain
#   does NOT carry (clients.workspace_root + service.yaml ip_client_binding),
#   validates every binding_value via the AP-1 contract, and applies it into a
#   v6 governance.db. NOT a runtime write surface; the store binding writer
#   lands in AP-3.
# DocID: "bca6510a050000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Identity"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pyyaml"
# ---

"""BL-062 AP-2 live-delta capture + apply (Path X, operational one-shot).

Captures the two seedable-local values that migrate+seed+baseline do NOT
reproduce (concept 2.5):

  * ``clients.workspace_root``            (verbatim, incl. lowercase 'd:\\Lab')
  * ``service.yaml http.ip_client_binding`` -> ``client_bindings`` rows

Every ``ip_allowlist`` value is validated through the AP-1 contract
(``identity.is_valid_binding_value``) BEFORE it is emitted or applied -- the
migration path is not a back door around store validation (concept 4).

Reads are read-only against the live DB (``mode=ro&immutable=1``). The apply
side writes ``workspace_root`` through the validated ``GovernanceTooling``
setter and ``client_bindings`` through ``GovernanceTooling.replace_active_
client_bindings`` (BL-062 AP-3.5), which owns binding_value validation and the
all-or-nothing delete+insert transaction.

Run ``python -m Gepetto.MK.governance.bl062_ap2.capture_delta`` to print the
captured delta as JSON (read-only; nothing is written).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import yaml

from Gepetto.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    is_valid_binding_value,
)
from Gepetto.MK.governance.tooling import GovernanceTooling

# bl062_ap2/ -> governance/ ; parents[4] -> D:\Lab
_GOV_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[4]

DEFAULT_GOVERNANCE_DB = _GOV_DIR / "data" / "governance.db"
DEFAULT_SERVICE_YAML = (
    _REPO_ROOT / "Gepetto" / "EC" / "file_service" / "config" / "service.yaml"
)

SCHEMA_VERSION_EXPECTED = 6
_CAPTURE_ACTOR = "bl062_ap2_capture"

_BINDING_KIND = {
    "ip_allowlist": BindingKind.IP_ALLOWLIST,
    "process_anchor": BindingKind.PROCESS_ANCHOR,
}


# ==========================================================================
# Capture (read-only)
# ==========================================================================


def capture(
    governance_db: Path = DEFAULT_GOVERNANCE_DB,
    service_yaml: Path = DEFAULT_SERVICE_YAML,
) -> dict:
    """Capture the deployment-local delta as a JSON-serialisable dict.

    Read-only: the DB is opened ``mode=ro&immutable=1`` and service.yaml is
    only read. Raises ``ValueError`` (emitting nothing) if any IP binding
    value fails the AP-1 contract.
    """
    governance_db = Path(governance_db)
    service_yaml = Path(service_yaml)

    # --- workspace_root (live clients, read-only) -------------------------
    uri = f"file:{governance_db}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        workspace_root = {
            cid: root
            for cid, root in conn.execute(
                "SELECT client_id, workspace_root FROM clients "
                "WHERE workspace_root IS NOT NULL ORDER BY client_id"
            )
        }

    # --- ip_client_binding -> client_bindings rows ------------------------
    cfg = yaml.safe_load(service_yaml.read_text(encoding="utf-8")) or {}
    ip_binding = (cfg.get("http") or {}).get("ip_client_binding") or {}

    invalid: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    bindings: list[dict] = []
    for ip, client_ids in ip_binding.items():
        if not is_valid_binding_value(BindingKind.IP_ALLOWLIST, str(ip)):
            invalid.append(str(ip))
            continue
        for cid in client_ids or []:
            key = (cid, "ip_allowlist", str(ip))
            if key in seen:
                continue
            seen.add(key)
            bindings.append(
                {
                    "client_id": cid,
                    "binding_kind": "ip_allowlist",
                    "binding_value": str(ip),
                    "status": "active",
                }
            )

    if invalid:
        raise ValueError(
            f"refusing to emit: invalid ip_allowlist binding_value(s) "
            f"{invalid} in {service_yaml}"
        )

    bindings.sort(
        key=lambda b: (b["client_id"], b["binding_kind"], b["binding_value"])
    )

    return {
        "captured_from": {
            "governance_db": str(governance_db),
            "service_yaml": str(service_yaml),
        },
        "schema_version_expected": SCHEMA_VERSION_EXPECTED,
        "workspace_root": workspace_root,
        "client_bindings": bindings,
    }


# ==========================================================================
# Apply (writes into a v6 governance.db)
# ==========================================================================


def apply_delta(db_path: Path, delta: dict, *, actor: str = _CAPTURE_ACTOR) -> None:
    """Apply a captured delta into a v6 governance.db.

    ``workspace_root`` is written through the validated ``GovernanceTooling``
    setter; ``client_bindings`` through ``replace_active_client_bindings``
    (BL-062 AP-3.5), which owns binding_value validation and the all-or-nothing
    delete+insert transaction. The delta targets already-existing clients, so
    the writer's existing-client gate is satisfied. Bindings are grouped per
    client so each client's full set lands in one replace call (delete+insert),
    matching the captured set exactly.
    """
    db_path = Path(db_path)

    tooling = GovernanceTooling(db_path)
    for cid, root in delta["workspace_root"].items():
        tooling.set_workspace_root(cid, root, actor=actor)

    # Group captured bindings by client; map the binding_kind string to the
    # enum (unknown kind = a corrupt delta, not a value-validity problem, so it
    # is rejected here). Value validity is the writer's job -- not re-checked.
    by_client: dict[str, list[BindingSpec]] = {}
    for b in delta["client_bindings"]:
        kind = _BINDING_KIND.get(b["binding_kind"])
        if kind is None:
            raise ValueError(f"refusing to apply unknown binding_kind: {b}")
        by_client.setdefault(b["client_id"], []).append(
            BindingSpec(kind, b["binding_value"])
        )

    for cid, specs in by_client.items():
        tooling.replace_active_client_bindings(cid, specs, actor=actor)


# ==========================================================================
# Verify (read-only) — reused by the rehearsal and the post-rebuild check
# ==========================================================================


def verify_delta(db_path: Path, delta: dict) -> tuple[bool, list[str]]:
    """Read-only verification of a rebuilt v6 DB against a captured delta.

    Runs ``PRAGMA integrity_check`` + ``PRAGMA foreign_key_check``, confirms
    the schema version, and reconciles every captured workspace_root + binding
    (incl. internal_2's two IPs). Returns ``(ok, report_lines)``.
    """
    db_path = Path(db_path)
    lines: list[str] = []
    ok = True

    def _c(label: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        mark = "PASS" if passed else "FAIL"
        lines.append(f"  [{mark}] {label}{(' — ' + detail) if detail else ''}")

    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        integ = conn.execute("PRAGMA integrity_check").fetchall()
        integ_ok = len(integ) == 1 and integ[0][0] == "ok"
        _c("integrity_check", integ_ok, "ok" if integ_ok else repr([tuple(r) for r in integ]))
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        _c("foreign_key_check", len(fk) == 0, f"{len(fk)} violation(s)")
        ver = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
        _c(
            f"schema_version == {SCHEMA_VERSION_EXPECTED}",
            ver == SCHEMA_VERSION_EXPECTED,
            f"got {ver}",
        )
        for cid, root in delta["workspace_root"].items():
            got = conn.execute(
                "SELECT workspace_root FROM clients WHERE client_id = ?", (cid,)
            ).fetchone()
            _c(
                f"workspace_root[{cid}] verbatim",
                got is not None and got[0] == root,
                f"want {root!r} got {got[0] if got else None!r}",
            )
        present = {
            (r["client_id"], r["binding_kind"], r["binding_value"])
            for r in conn.execute(
                "SELECT client_id, binding_kind, binding_value FROM client_bindings"
            )
        }
        want = {
            (b["client_id"], b["binding_kind"], b["binding_value"])
            for b in delta["client_bindings"]
        }
        _c("all captured bindings present", want.issubset(present),
           f"missing {sorted(want - present)}")
        _c("no extra bindings", present == want, f"extra {sorted(present - want)}")
        i2 = {
            r[0]
            for r in conn.execute(
                "SELECT binding_value FROM client_bindings "
                "WHERE client_id='internal_2' AND binding_kind='ip_allowlist'"
            )
        }
        _c("internal_2 keeps both IPs",
           {"127.0.0.1", "192.168.50.197"}.issubset(i2), f"got {sorted(i2)}")

    return ok, lines


# ==========================================================================
# CLI — capture (read-only) | apply (write) | verify (read-only)
# ==========================================================================


def _load_delta(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.MK.governance.bl062_ap2.capture_delta",
        description="BL-062 AP-2 delta capture / apply / verify.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cap = sub.add_parser("capture", help="Read live delta -> JSON (read-only).")
    p_cap.add_argument("--governance-db", default=str(DEFAULT_GOVERNANCE_DB))
    p_cap.add_argument("--service-yaml", default=str(DEFAULT_SERVICE_YAML))
    p_cap.add_argument("--out", default=None, help="Write JSON here vs. stdout.")

    p_app = sub.add_parser("apply", help="Apply a captured delta into a v6 DB.")
    p_app.add_argument("--db", required=True, help="Target v6 governance.db.")
    p_app.add_argument("--delta", required=True, help="Captured delta JSON.")

    p_ver = sub.add_parser("verify", help="Verify a rebuilt DB vs. a delta.")
    p_ver.add_argument("--db", required=True)
    p_ver.add_argument("--delta", required=True)

    args = parser.parse_args(argv)

    if args.cmd == "capture":
        try:
            delta = capture(Path(args.governance_db), Path(args.service_yaml))
        except (OSError, ValueError, sqlite3.DatabaseError) as e:
            print(f"capture failed: {e}", file=sys.stderr)
            return 1
        text = json.dumps(delta, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"wrote {args.out}", file=sys.stderr)
        else:
            sys.stdout.write(text)
        return 0

    if args.cmd == "apply":
        apply_delta(Path(args.db), _load_delta(args.delta))
        print(f"applied delta to {args.db}", file=sys.stderr)
        return 0

    # verify
    ok, lines = verify_delta(Path(args.db), _load_delta(args.delta))
    print("\n".join(lines))
    print(f"VERIFY: {'GREEN' if ok else 'RED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(_main())
