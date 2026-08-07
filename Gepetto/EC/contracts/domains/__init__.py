# ---
# Header_Standard: "V1.4"
# Title: "EC Contracts Domains"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Domains"
# FilePath: "Gepetto/EC/contracts/domains/__init__.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Package for toolset-scoped contract DOMAINS. One module per ToolSet holds
#   that toolset's model-facing declared VALUES (input constraints today);
#   facet_model holds the value-free meta-model that types them. Every domain
#   module is a stdlib-only leaf -- no import of any Gepetto module, and in
#   particular never of the runtime layer it constrains (D5: contracts ->
#   file_service is forbidden; the dependency runs the other way).
# DocID: "bl122-contracts-domains-pkg-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Toolset-scoped contract domains: the declared VALUES, one module per ToolSet.

Split of concern against ``facet_model``:

- ``facet_model`` = the meta-model. WHAT KINDS of constraint may be declared.
  Carries no domain value; a bare constant like ``(1, 500)`` appearing there
  is a defect.
- ``domains/<toolset>.py`` = the declared values for one ToolSet. Carries no
  meta-model; it names facets by string and the tests prove those names
  resolve.
"""
