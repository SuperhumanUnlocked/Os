"""Cluster-scoped contract domains: the declared VALUES, one module per cluster.

Split of concern against ``facet_model``:

- ``facet_model`` = the meta-model. WHAT KINDS of constraint may be declared.
  Carries no domain value; a bare constant like ``(1, 500)`` appearing there
  is a defect.
- ``domains/<cluster>.py`` = the declared values for one cluster. Carries no
  meta-model; it names facets by string and the tests prove those names
  resolve.
"""
