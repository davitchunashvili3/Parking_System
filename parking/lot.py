"""The car park itself: a grid map, its bays, the gate and the buildings."""

# G gate · . road · ~ pedestrian crossing · # kerb or green
# S standard · V VIP · D accessible · E electric · A B C building entrances
MAP = (
    "##A##########B#####",
    "#VVVVDDSSSSSSDDEEE#",
    "#.................#",
    "#.SSSSSS.#.SSSSSS.#",
    "#.SSSSSS~#.SSSSSS.#",
    "#.................C",
    "#.SSSSSS.#.SSSSSS.#",
    "#.SSSSSS.#.SSSSSS.#",
    "#.................#",
    "#SSSSSSSGSSSSSSSSS#",
)
CATEGORIES = ("standard", "vip", "disabled", "ev")
_BAY = dict(zip("SVDE", CATEGORIES, strict=True))

CELLS = {(r, c): ch for r, line in enumerate(MAP) for c, ch in enumerate(line)}
GATE = next(cell for cell, ch in CELLS.items() if ch == "G")
BUILDINGS = {ch: cell for cell, ch in CELLS.items() if ch in "ABC"}


def _number_bays():
    """Bays are lettered per row and numbered left to right: A1, A2 ... F16."""
    rows = sorted({r for (r, _), ch in CELLS.items() if ch in _BAY})
    for letter, row in zip("ABCDEFGH", rows):
        cols = sorted(c for (r, c), ch in CELLS.items() if r == row and ch in _BAY)
        for number, col in enumerate(cols, start=1):
            yield f"{letter}{number}", (row, col)


BAYS = dict(_number_bays())
INITIAL_CATEGORY = {bay: _BAY[CELLS[cell]] for bay, cell in BAYS.items()}


def walk(bay: str, building: str) -> int:
    """Walking distance in map cells; pedestrians may cut between parked cars."""
    (r1, c1), (r2, c2) = BAYS[bay], BUILDINGS[building]
    return abs(r1 - r2) + abs(c1 - c2)
