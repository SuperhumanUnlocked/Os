"""Structured log parsing."""


def parse(lines):
    r"""Parse log lines such as

        2024-05-01T12:00:00Z WARN disk=sda1 used=97 msg="disk almost full"

    A line is: a UTC timestamp YYYY-MM-DDTHH:MM:SSZ, one space, a level (DEBUG,
    INFO, WARN or ERROR), then zero or more fields, each one space followed by
    key=value. A key is a letter or underscore followed by letters, digits or
    underscores. A value is either a bare token (no spaces, no double quote)
    or a double-quoted string in which \" stands for a quote and \\ for a
    backslash. Return one dict {"time", "level", "fields"} per matching line
    (fields: a dict of key -> value as str; a repeated key keeps its last
    value) and skip every line that does not match exactly.
    """
    raise NotImplementedError
