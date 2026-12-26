"""Saved door costs for the remake's Gerudo Training Ground central maze.

Topology comes from the Room_08 door placements and native wall/iron-bar meshes.
Only reviewed identifiers and connectivity are shipped here, never game assets.
The two right-hand locks form a separate dead end; spending keys there does not
open the left-hand route. The central fence becomes a return shortcut once its
inside switch has been pressed.
"""
from heapq import heappop, heappush

KEY_COUNTER = "DungeonInfo.GerudoTrainingGround.SmallKeyNum"
SHORTCUT = "GerudoTrainingGround_Dungeon_WiremeshtoFall"

# (compartment A, compartment B, shutter placement ID); 0 is the front lobby.
DOORS = (
    (0, 1, 13610050855796186379),
    (1, 2, 11279749999185960905),
    (2, 3, 4054769999674403462),
    (3, 4, 16099041652987252990),
    (4, 5, 1782957447756991766),
    (5, 6, 13961115460808423078),
    (6, 7, 4861722785202029276),
    (0, 8, 11215020957634035781),
    (8, 9, 9161635131903213609),
)
CHESTS = {
    "Gerudo Training Ground Maze Path First Chest": (2, 4),
    "Gerudo Training Ground Maze Path Second Chest": (4, 6),
    "Gerudo Training Ground Maze Path Third Chest": (5, 7),
    "Gerudo Training Ground Maze Path Final Chest": (7, 9),
}


def _opened(save, actor):
    chain = "IsChainLockDoorOpen." + str(actor)
    keep = "IsDoorKeepOpen." + str(actor)
    if save.val(chain) == 1 or save.val(keep) == 1:
        return True
    return False if save.has(chain) else None


def _costs(states, shortcut, unknown_open):
    edges = [[] for _ in range(10)]
    for (a, b, _), opened in zip(DOORS, states):
        cost = 0 if opened is True or opened is None and unknown_open else 1
        edges[a].append((b, cost))
        edges[b].append((a, cost))
    if shortcut is True or shortcut is None and unknown_open:
        edges[0].append((7, 0))
        edges[7].append((0, 0))
    costs = [99] * len(edges)
    costs[0] = 0
    queue = [(0, 0)]
    while queue:
        distance, node = heappop(queue)
        if distance != costs[node]:
            continue
        for neighbour, cost in edges[node]:
            value = distance + cost
            if value < costs[neighbour]:
                costs[neighbour] = value
                heappush(queue, (value, neighbour))
    return costs


def access(save):
    """Per-chest access bounds from current keys and persistent open-door flags.

    Missing door state remains uncertain unless the player can afford even the
    worst-case path. Historical key receipts and the aggregate door count are
    deliberately not used to guess which branch was opened.
    """
    states = [_opened(save, actor) for _, _, actor in DOORS]
    shortcut = save.val(SHORTCUT) == 1 if save.has(SHORTCUT) else None
    low, high = _costs(states, shortcut, True), _costs(states, shortcut, False)
    keys = save.count(KEY_COUNTER) if save.has(KEY_COUNTER) else None
    result = {}
    for name, (node, _) in CHESTS.items():
        ready = None
        if high[node] == 0 or keys is not None and high[node] <= keys:
            ready = True
        elif keys is not None and low[node] > keys:
            ready = False
        result[name] = dict(reachable=ready, minimum_keys=low[node], maximum_keys=high[node])
    return result


def apply(world, save):
    """Replace only the known donor thresholds; retain parent-region access."""
    key = world.item_ix.get("Small Key (Gerudo Training Ground)")
    if key is None:
        return {}
    states = access(save)
    changed = {}
    for loc, name in enumerate(world.loc_name):
        source = name.split(" @ ", 1)[0]
        if (source in CHESTS and world.region_name[world.loc_region[loc]] == "Gerudo Training Ground Lobby"
                and world.loc_rule[loc] == ["h", key, CHESTS[source][1]]):
            status = states[source]["reachable"]
            world.loc_rule[loc] = ["and", [status is True, ["ageis", "adult"]]]
            changed[loc] = states[source]
    return changed
