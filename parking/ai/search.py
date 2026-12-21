"""Search: A* finds the cheapest drive from the gate to a bay on the lot map."""

from heapq import heappop, heappush
from itertools import count

from ..lot import CELLS, GATE

COST = {"G": 1, ".": 1, "~": 6}  # crossing a footpath costs more than the 4-cell detour around it


def _neighbours(cell, goal):
    r, c = cell
    for nxt in ((r - 1, c), (r, c + 1), (r + 1, c), (r, c - 1)):
        if nxt == goal or CELLS.get(nxt) in COST:
            yield nxt


def find_route(goal, start=GATE, strategy="astar"):
    """Return {path, cost, explored}, or None if the goal cannot be reached.

    astar orders the frontier by g + h (h = Manhattan distance, which never overestimates);
    bfs orders it by number of steps and ignores what each cell costs.
    """
    tie = count()
    frontier = [(0, next(tie), 0, 0, start, None)]
    parent = {}
    while frontier:
        _, _, cost, steps, cell, previous = heappop(frontier)
        if cell in parent:
            continue
        parent[cell] = previous
        if cell == goal:
            explored = list(parent)
            path = [cell]
            while parent[path[-1]] is not None:
                path.append(parent[path[-1]])
            return {"path": path[::-1], "cost": cost, "explored": explored}
        for nxt in _neighbours(cell, goal):
            if nxt not in parent:
                g = cost + COST.get(CELLS[nxt], 1)
                h = abs(nxt[0] - goal[0]) + abs(nxt[1] - goal[1])
                priority = g + h if strategy == "astar" else steps + 1
                heappush(frontier, (priority, next(tie), g, steps + 1, nxt, cell))
    return None
