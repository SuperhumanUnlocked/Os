# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Application Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "os_organism.EC.DeviceAgents"
# FilePath: "os_organism/EC/device_agents/app/__init__.py"
# Layer: "Orchestration"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Device Agent FastAPI application package (resolver + runtime executor)."
# DocID: "da-app-pkg-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

# Single source of truth for the agent version; consumed by deploy.build to pair
# each profile bundle with the agent it was built and tested against.
__version__ = "1.0.13"
