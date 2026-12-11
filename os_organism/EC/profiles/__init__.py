"""
EC Profiles — the profile-reconcile composition seam.

The package a Registry write notifies, and the package that owns the
reconciler which converges a client's generated profile release onto its
device. WO-3-B1b lands only the vocabulary the trigger seam speaks
(`contracts`); the reconciler, its hook factory and the
`python -m os_organism.EC.profiles reconcile` CLI are WO-3-B2.

Why the contracts live here and not in `EC/registry`: the Registry is the
authority for what a profile *is*, and it must be able to announce a
committed change without knowing who converges it. Putting the
announcement vocabulary in the reconciling package keeps that direction
one-way — `registry` imports `profiles.contracts`, never the reverse, and
`persistence` is on neither side of it.

PUBLIC SURFACE. `reconcile_client_bundle` is what a
caller outside this package asks for "converge this client's device". It is
re-exported here so a consumer imports the PACKAGE and not a module inside it:
the composition of binding load, store lifetime, authority gate and deploy
port is this package's business, and a consumer that reached past this line
would be re-implementing it — which is exactly what the Router's D6 route was
doing before this AP.
"""
from os_organism.EC.profiles.contracts import BundleRefusal, ClientBundleOutcome
from os_organism.EC.profiles.reconcile import reconcile_client_bundle

__all__ = [
    "BundleRefusal",
    "ClientBundleOutcome",
    "reconcile_client_bundle",
]
