# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Deploy Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/deploy/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Deploy-side manifest models and pure validators for the device-agent bundle (release + profile manifests, spec/script pairing, sha256 verification, SemVer min-agent gate)."
# DocID: "da-deploy-pkg-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
from .manifests import (
    AgentInfo,
    FileEntry,
    ManifestValidationError,
    ProfileEntry,
    ProfileManifest,
    ReleaseManifest,
    SourceProvenance,
    check_min_agent_version,
    compute_hashes,
    validate_pairing,
    verify_hashes,
)

__all__ = [
    "AgentInfo",
    "FileEntry",
    "ManifestValidationError",
    "ProfileEntry",
    "ProfileManifest",
    "ReleaseManifest",
    "SourceProvenance",
    "check_min_agent_version",
    "compute_hashes",
    "validate_pairing",
    "verify_hashes",
]
