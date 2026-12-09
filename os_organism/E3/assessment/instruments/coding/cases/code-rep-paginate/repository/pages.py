"""Pagination."""


def page_count(total, per_page):
    """How many pages `total` items fill; ValueError when per_page < 1."""
    if per_page < 1:
        raise ValueError("per_page must be positive")
    return (total + per_page - 1) // per_page


def paginate(items, page, per_page):
    """The items of the 1-based `page`.

    A page past the end is empty. ValueError when page < 1 or per_page < 1.
    """
    page_count(len(items), per_page)
    if page < 1:
        raise ValueError("pages start at 1")
    start = page * per_page
    return items[start:start + per_page]
