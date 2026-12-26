"""Saved access to the two submerged chests in the remake's main well room."""

DRAINED = "BottomOfTheWell_Room_01_Blow_Ocarina"
MAIN = "Bottom of the Well Main Area"
FRONT = "Bottom of the Well Front Center Bombable Chest"
LEFT = "Bottom of the Well Underwater Left Chest"
LEFT_FLAG = "IsTreasureBoxOpen.12988877782812797760"


def can_drain(save, items):
    """Use the inner water level or the player's actual ability to lower it."""
    return save.val(DRAINED) == 1 or (
        items.get("Ocarina", 0) > 0 and items.get("Zeldas Lullaby", 0) > 0
    )


def apply(result, search, age, save, items):
    """Correct the displayed routes after search, leaving other rewards alone.

    Older graphs put the front chest behind a bomb check and the side chest
    in the Dead Hand region. Both physical chests are in room 01. Use the
    reached main room, including shuffled entrance restrictions, and never
    treat a song inferred from an uncollected fixed reward as already owned.
    """
    world = search.w
    if MAIN not in world.region_name:
        return
    ready = age == 1 and search.reached[age][world.region_name.index(MAIN)] and can_drain(save, items)
    if FRONT in result:
        result[FRONT] = ready
    if LEFT in result or save.has(LEFT_FLAG):
        result[LEFT] = ready
