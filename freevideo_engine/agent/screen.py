"""Where people stand in the picture, from a script's words: shared by the storyboard, the Ensemble shot and the
prompt writer (drama), so all three read "Scarlett stands left" the same way (11 Dec 2026)."""


def side_of(action, name):
    """'left' or 'right' when the words soon after the name place that person on a side of the picture, else None."""
    low = (action or '').lower()
    at = low.find(name.lower())
    near = low[at:at + 80] if at >= 0 else ''
    sides = [(near.find(word), word) for word in ('left', 'right') if word in near]
    return min(sides)[1] if sides else None
