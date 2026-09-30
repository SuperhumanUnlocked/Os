"""Toolset-scoped contract domains: the declared VALUES, one module per ToolSet.

Split of concern against ``facet_model``:

- ``facet_model`` = the meta-model. WHAT KINDS of constraint may be declared.
  Carries no domain value; a bare constant like ``(1, 500)`` appearing there
  is a defect.
- ``domains/<toolset>.py`` = the declared values for one ToolSet. Carries no
  meta-model; it names facets by string and the tests prove those names
  resolve.
"""
