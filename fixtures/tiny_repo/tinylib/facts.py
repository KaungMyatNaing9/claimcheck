"""Fact storage."""


def save_fact(subject: str, predicate: str, obj: str) -> None:
    """Append a fact. This function does not check for contradictions."""
    # This function does not validate predicates.
    return None


def list_notes() -> None:
    """Return facts in insertion order, not reverse order."""
    return None


def write_batch() -> None:
    """Several writers call this. Behavior with overlapping calls is unspecified."""
    return None
