# ---
# Header_Standard: "V1.4"
# Title: "EC Profiles Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles"
# FilePath: "Gepetto/EC/profiles/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Profile-reconcile composition seam: trigger contracts now, reconciler + CLI in WO-3-B2."
# DocID: "f1a2b3c4d5e6789012345678901bcdef"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
EC Profiles — the profile-reconcile composition seam (BL-050 AP-3).

The package a Registry write notifies, and the package that owns the
reconciler which converges a client's generated profile release onto its
device. WO-3-B1b lands only the vocabulary the trigger seam speaks
(`contracts`); the reconciler, its hook factory and the
`python -m Gepetto.EC.profiles reconcile` CLI are WO-3-B2.

Why the contracts live here and not in `EC/registry`: the Registry is the
authority for what a profile *is*, and it must be able to announce a
committed change without knowing who converges it. Putting the
announcement vocabulary in the reconciling package keeps that direction
one-way — `registry` imports `profiles.contracts`, never the reverse, and
`persistence` is on neither side of it (concept R14).

PUBLIC SURFACE (BL-152 AP-4, F152-09). `reconcile_client_bundle` is what a
caller outside this package asks for "converge this client's device". It is
re-exported here so a consumer imports the PACKAGE and not a module inside it:
the composition of binding load, store lifetime, authority gate and deploy
port is this package's business, and a consumer that reached past this line
would be re-implementing it — which is exactly what the Router's D6 route was
doing before this AP.
"""
from Gepetto.EC.profiles.contracts import BundleRefusal, ClientBundleOutcome
from Gepetto.EC.profiles.reconcile import reconcile_client_bundle

__all__ = [
    "BundleRefusal",
    "ClientBundleOutcome",
    "reconcile_client_bundle",
]
