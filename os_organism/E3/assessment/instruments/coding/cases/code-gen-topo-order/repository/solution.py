"""Dependency ordering."""


def order(dependencies):
    """Every node, each one after all of its dependencies.

    `dependencies` maps a node (a str) to the list of nodes it depends on; a
    node that only appears as a dependency is a node too, and a dependency may
    be listed more than once. Whenever several nodes are ready, take the
    alphabetically smallest first, so the answer is unique. Return a list.
    Raise ValueError if the dependencies contain a cycle (a node depending on
    itself included).
    """
    raise NotImplementedError
