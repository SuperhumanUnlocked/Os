"""Provision a fresh candidate state root for the MCP HTTP origin (dev only).

    python tools/provision_mcp_http_candidate.py <root> --anchor dummy-<id>

Creates, under an absent or empty ``<root>``:

* ``governance/governance.db`` -- ``provision_test_governance_db`` with slot
  ``external_3`` ("Grok") active, file_access read=session /
  write=confirmation, workspace ``<root>/workspace``; its dummy binding is
  replaced by ``seed_anchor_binding`` with the given dummy anchor;
* ``access/access.db`` -- ``prepare_access_data_dir``;
* ``workspace/`` -- the slot's workspace root.

Start the origin on it with the lane's release-level MCP entry,
``bin/os-mcp.cmd --http --candidate-state-root <root>`` (the pass-through
``Gepetto/bin/gepetto-mcp.cmd`` reaches the same entry), and
``ACCESS_ADAPTER_ANCHOR=<the dummy anchor>``.

The dotted adapter module path is deliberately not spelled here: the consumer
map reads any ``Gepetto.<...>`` string as an import, and this script would
then count as an importer of the MCP adapter that no Family bounds.

Refuses outside a development checkout, a non-dummy anchor, a non-empty or
relative root, and any root under productive state. No SQL of its own, no copy
of any store, no network.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from Gepetto.EC.file_service.test_support import (  # noqa: E402
    prepare_access_data_dir,
    seed_anchor_binding,
)
from Gepetto.MK.governance.testing import (  # noqa: E402
    SlotActivation,
    provision_test_governance_db,
)
from Gepetto.persistence.state_root import (  # noqa: E402
    admit_state_path,
    dev_checkout_refusal,
)

CLIENT_ID = "external_3"
DISPLAY_NAME = "Grok"
GRANTS = {"file_access": {"read": "session", "write": "confirmation"}}
_DUMMY_ANCHOR = re.compile(r"dummy-[A-Za-z0-9._-]{8,}")


class ProvisionRefused(Exception):
    pass


def provision(root: Path, anchor: str) -> dict[str, Path]:
    """Create the candidate root; return its store paths."""
    refusal = dev_checkout_refusal()
    if refusal is not None:
        raise ProvisionRefused(f"development checkout only: {refusal}")
    if not _DUMMY_ANCHOR.fullmatch(anchor):
        raise ProvisionRefused("the anchor must be a dummy: dummy-<8+ chars>")
    if not root.is_absolute():
        raise ProvisionRefused("the root must be an absolute path")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ProvisionRefused(f"the root must be absent or empty: {root}")
    if admit_state_path(root) is not None:
        raise ProvisionRefused(f"{root} is productive state")
    workspace = root / "workspace"
    governance_dir = root / "governance"
    workspace.mkdir(parents=True, exist_ok=True)
    governance_dir.mkdir()
    governance_db = provision_test_governance_db(
        governance_dir,
        clients=[CLIENT_ID],
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot=CLIENT_ID,
                display_name=DISPLAY_NAME,
                workspace_root=str(workspace),
                grants=GRANTS,
            )
        ],
    )
    seed_anchor_binding(governance_db, CLIENT_ID, anchor)
    access_db = prepare_access_data_dir(root / "access")
    return {"governance": governance_db, "access": access_db, "workspace": workspace}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--anchor", required=True, help="dummy-<id>, never a real anchor"
    )
    args = parser.parse_args(argv)
    try:
        paths = provision(args.root, args.anchor)
    except ProvisionRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for name, path in paths.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
