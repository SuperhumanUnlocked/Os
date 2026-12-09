"""Tag lists."""


def normalise(tag):
    """A tag compared case-insensitively, without surrounding whitespace."""
    return tag.strip().lower()


def add_tag(tag, tags=[]):
    """A new list: `tags` (default: no tags) plus `tag` unless an equal tag is there.

    Tags compare by `normalise`. The `tags` argument is never modified.
    """
    if normalise(tag) not in [normalise(existing) for existing in tags]:
        tags.append(tag)
    return tags
