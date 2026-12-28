"""Read-only, spoiler-free native save state for the PopTracker companion.

No AP connection, game commands, save locks or writes are used here. Inventory
comes from the save, including vanilla/native gifts, rather than item receipts.
Only selected AP source identities and their completion flags leave this module.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import struct

from .access_logic import AccessLogic, Ctx, Search, ev
from .catalog import CHESTS, ITEM_DATA, LOCATION_IDS, SHOP_CHECKS
from .network_catalog import murmur3
from .room_identity import token as room_token
from .save_bridge import COMPLETE, Snapshot, caption_time, save_path
from . import well_water


ERROR_CODES = frozenset({"no_profile", "room_unavailable", "room_mismatch", "save_unavailable",
                         "save_changing", "invalid_save", "read_error"})


class SnapshotError(ValueError):
    """The companion should retain no fresh/green state after this error."""

    def __init__(self, message, code="invalid_save"):
        super().__init__(message)
        self.code = code if code in ERROR_CODES else "read_error"


OWNERS = {
    "Item_Range_Bow": "Weapon_Range_Bow", "Item_Range_SlingShot": "Weapon_Range_SlingShot",
    "Item_Sword_Kokiri": "Weapon_Sword_Kokiri", "Item_Sword_Giant": "Weapon_Sword_Giant",
    "Item_Sword_Biggoron": "Weapon_Sword_Biggoron", "TBox_Shield_Deku": "Weapon_Shield_Deku",
    "TBox_Shield_Hylian": "Weapon_Shield_Hylian", "Item_Shield_Mirror": "Weapon_Shield_Mirror",
    "Obj_Armor_Goron": "Armor_Adult_Goron", "Obj_Armor_Zora": "Armor_Adult_Zora",
    "Item_HeavyBoot": "Armor_Adult_HeavyBoot", "Item_HoverBoot": "Armor_Adult_HoverBoot",
    "Item_GlassTruth": "Armor_GlassTruth", "Item_Gauntlet_Goron": "Armor_Child_Gauntlet_Goron",
    "Item_Gauntlet_Silver": "Armor_Adult_Gauntlet_Silver", "Item_Gauntlet_Gold": "Armor_Adult_Gauntlet_Gold",
    **{"Item_Mask_" + mask: "Armor_Child_Mask_" + mask
       for mask in ("Keaton", "Skull", "Spooky", "Bunny", "Goron", "Zora", "Gerudo", "Truth")},
}
DUNGEONS = {
    "Deku Tree": "InsideTheDekuTree", "Dodongos Cavern": "DodongoCavern",
    "Jabu Jabus Belly": "InsideJabuJabuBelly", "Forest Temple": "ForestTemple", "Fire Temple": "FireTemple",
    "Water Temple": "WaterTemple", "Shadow Temple": "ShadowTemple", "Spirit Temple": "SpiritTemple",
    "Bottom of the Well": "BottomOfTheWell", "Ice Cavern": "IceCavern",
    "Gerudo Training Ground": "GerudoTrainingGround", "Thieves Hideout": "GerudoFortress",
    "Ganons Castle": "InsideGanonCastle",
}
BOTTLE_ITEMS = {
    "Empty": "Bottle", "RedPotion": "Bottle with Red Potion", "GreenPotion": "Bottle with Green Potion",
    "BluePotion": "Bottle with Blue Potion", "BlueFire": "Bottle with Blue Fire", "Fish": "Bottle with Fish",
    "Letter": "Rutos Letter", "BigPoe": "Bottle with Big Poe", "Poe": "Bottle with Poe",
    "Bug": "Bottle with Bugs", "Fairy": "Bottle with Fairy", "MaxMilk": "Bottle with Milk", "HalfMilk": "Bottle with Milk",
}
BOTTLE_HASHES = {murmur3(name): name for name in BOTTLE_ITEMS}
AMMO = {"bombs": "Item_Bomb", "bombchus": "Item_Bombchu", "arrows": "Item_Arrow_Normal",
        "seeds": "Item_DekuSeed", "sticks": "Item_DekuStick", "nuts": "Item_DekuNut"}
GRAVEYARD_BEAN = "IsPlantedMagicBean_SmallFarm.17500344509500247365"
GRAVEYARD_LEDGE = "Graveyard Freestanding PoH"
KOKIRI_CENTER_ROCK = "KF Child Rock 11"
COW_GROTTO_LEFT_POT = "LLR Talons House Pot 1"
JABU_SWITCH_CRATE = "Jabu Jabus Belly Before Boss Remake Crate 1"
JABU_SWITCH_SOLVED = "Insidejabujabu_Room1_Cleared"
DEKU_QUEST_STEP = "Step_Get_StoneOfForest"
SLINGSHOT_GRASS = frozenset(f"Deku Tree Grass {i}" for i in (6, 10, 11))
SLINGSHOT_ROOM = "Deku Tree Slingshot Room"
WINDMILL_LEDGE = "Kak Windmill Freestanding PoH"
STORMS_POTS = {f"Zora River {label} Remake Pot {n}": age
               for age, label in enumerate(("Adult", "Child")) for n in range(1, 5)}
DMT_STORMS_RUPEES = frozenset({"DMT Rock Red Rupee", *(f"Death Mountain Remake Rupee {i}" for i in range(1, 6))})
FIELD_GROTTO_RUPEES = frozenset(f"Lake Hylia Remake Rupee {i}" for i in range(1, 4))
FIELD_GROTTO_COVER = 5432128860529907978  # Shared NoRespawn key of the cracked cover near Zora River.
FIELD_POOL_CRATES = {f"Lon Lon Ranch {label} Remake Crate {n}": age
                     for age, (label, count) in enumerate((("Adult", 2), ("Child", 3)))
                     for n in range(1, count + 1)}
FIELD_POOL_COVER = 18359593268860138712  # Storms grotto west of the market, shared across ages.
RANCH_GROTTO_POTS = frozenset({"LLR Front Pot 4", *(f"LLR Rain Shed Pot {i}" for i in range(1, 4))})
RANCH_GROTTO_COVER = 6389410949530488865  # Child-only grotto with three Business Scrubs.
# These exact actors are submerged. Several other "LH Lab" rupees are
# physically in Hyrule Field or on an island, outside the laboratory pool.
LAB_POOL = frozenset({"LH Lab Remake Rupee 1", "LH Lab Remake Rupee 2",
                      "Lake Hylia Child Remake Crate 1", "LH Lab Adult Remake Crate 1"})
LAKE_DIVE = frozenset({"Lake Hylia Child Remake Rupee 7", "Lake Hylia Child Remake Rupee 8"})
DARUNIA_DOOR = "DarniaDoor_Opened"  # Native spelling, set by the child shutter.


class _Save:
    def __init__(self, data):
        parsed = Snapshot(data)
        self.data = bytes(data)
        self.actor_keys = parsed.actor_keys
        self.values = {flag: struct.unpack_from("<I", data, at)[0] for flag, at in parsed.offsets.items()}

    def has(self, name):
        return murmur3(name) in self.values

    def val(self, name, default=0):
        return self.values.get(murmur3(name), default)

    def stock(self, actor):
        return self.count("PouchData." + actor + ".StockNum")

    def count(self, name):
        value = self.val(name)
        return value if value < 0x80000000 else 0

    def owned(self, actor):
        actor = OWNERS.get(actor, actor)
        # Great-fairy capacity upgrades are tested by saved IsGet in the
        # native progressive flows; their pouch count is not authoritative.
        if actor in {"Item_FairyBless_MP", "Item_FairyBless_MPDouble", "Item_FairyBless_DefenseDouble"}:
            return self.val("IsGet." + actor) == 1
        # IsGet is historical for consumed trade items and lost shields.
        # Songs and some special items have no pouch counter, so use their flag.
        if self.has("PouchData." + actor + ".StockNum"):
            return self.stock(actor) > 0
        return self.val("IsGet." + actor) == 1

    def text(self, name, fallback=None):
        offset = self.val(name) or (self.values.get(fallback, 0) if fallback is not None else 0)
        if not 0 < offset < len(self.data):
            return None
        return self.data[offset:offset + 256].split(b"\0", 1)[0].decode("utf-8", errors="replace") or None

    def position(self):
        offset = self.val("PlayerStatus.SavePos")
        if not 0 < offset <= len(self.data) - 12:
            return None
        values = struct.unpack_from("<fff", self.data, offset)
        return list(values) if all(math.isfinite(value) for value in values) else None


def _inventory(save):
    items = dict.fromkeys(ITEM_DATA, 0)
    for name, metadata in ITEM_DATA.items():
        mode = metadata.get("mode")
        if mode == "tiers":
            items[name] = max((i + 1 for i, actor in enumerate(metadata["tiers"]) if save.owned(actor)), default=0)
        elif mode == "actor" and not name.startswith("Buy "):
            items[name] = int(save.owned(metadata["actor"]))
    # These are counted native resources, not counts of AP bundle receipts.
    items["Gold Skulltula Token"] = save.stock("Item_Token_Gold")
    items["Magic Bean"] = save.stock("Item_MagicBean")
    items["Deku Stick (1)"] = save.stock("Item_DekuStick")
    items["Bomb (1)"] = save.stock("Item_Bomb")
    items["Small Key (Treasure Chest Game)"] = save.count("MiniGame_SmallKeyNum")
    items["Bombchus"] = int(save.stock("Item_Bombchu") > 0 or save.val("IsGet.Item_Bombchu") == 1)
    # Several AP identities share this one native fragment counter. Do not
    # triple-count health or pretend the save distinguishes their origins.
    items["Piece of Heart"] = save.stock("Obj_Heart_Piece")
    items["Piece of Heart (Out of Logic)"] = 0
    items["Piece of Heart (Treasure Chest Game)"] = 0
    bottles = []
    for suffix in "ABCDE":
        if not save.stock("Bottle" + suffix):
            continue
        content = BOTTLE_HASHES.get(save.val("PlayerStatus.AssignableItem.BottleInfo.Bottle" + suffix + ".BottleItem"))
        bottles.append({"slot": suffix, "content": content or "Unknown"})
        # An unknown content still proves ownership of a bottle, but never a
        # particular item such as Ruto's Letter or Blue Fire.
        items[BOTTLE_ITEMS.get(content, "Bottle")] += 1
    keys = {}
    for dungeon, native in DUNGEONS.items():
        prefix = "DungeonInfo." + native + "."
        current = save.count(prefix + "SmallKeyNum")
        total = max(current, save.count(prefix + "SmallKeyTotalNum"))
        keys[dungeon] = {"current": current, "total": total}
        for kind, member in (("Small Key", "SmallKeyNum"), ("Boss Key", "IsGetBossKey"),
                             ("Map", "IsGetMap"), ("Compass", "IsGetCompass")):
            name = kind + " (" + dungeon + ")"
            if name in items:
                items[name] = total if kind == "Small Key" else int(save.val(prefix + member) == 1)
    stats = {"rupees": save.count("PlayerStatus.CurrentRupee"), "max_hearts": save.count("PlayerStatus.MaxLife") / 4,
             "magic_max": save.count("PlayerStatus.MPMax"), "ammo": {name: save.stock(actor) for name, actor in AMMO.items()},
             "dungeon_keys": keys, "bottles": bottles}
    return items, stats


def _validate(manifest, session, profile_token=None):
    try:
        selected = manifest["checks"]
        if not isinstance(selected, list) or len(set(selected)) != len(selected):
            raise ValueError()
        identities = {LOCATION_IDS[name]: name for name in selected}
        configured = {int(ident): entry for ident, entry in session["Checks"].items()}
        expected = room_token(manifest["room"], manifest["player"], manifest["seed_file"]["checksum"],
                              manifest.get("shuffle_master_sword", False), features=manifest.get("features"),
                              access_logic=manifest.get("access_logic"))
        if (manifest["token"] != session["Token"] or manifest["token"] != expected
                or profile_token is not None and profile_token != expected
                or str(manifest["room"]) != str(session["Room"]) or manifest["slot"] != session["Slot"]
                or manifest["player"] != session["Player"] or configured.keys() != identities.keys()):
            raise ValueError()
        for ident, name in identities.items():
            entry = configured[ident]
            if entry["Name"] != name or not isinstance(entry["Flags"], list) or any(
                    type(flag) is not int or not 0 <= flag < 2**32 for flag in entry["Flags"]):
                raise ValueError()
        return identities, configured
    except (KeyError, TypeError, ValueError, OverflowError):
        raise SnapshotError("The active room, player file and native session do not match.", "room_mismatch") from None


def _native_consumed(name, save):
    proof = {
        "LW Gift from Saria": ("HavePlayedEvent.Dm_Kokiri_0150", "HavePlayedEvent.Dm_Kokiri_0155",
                               "HavePlayedEvent.KokiriForest_ArriveLostWood"),
        "HF Ocarina of Time Item": ("HavePlayedEvent.HyruleField_DoorOfTime_GetOcarinaOfTime", "HavePlayedEvent.Dm_MelodyGet_Time"),
        "Song from Ocarina of Time": ("HavePlayedEvent.HyruleField_DoorOfTime_GetOcarinaOfTime", "HavePlayedEvent.Dm_MelodyGet_Time"),
        "Song from Saria": ("HavePlayedEvent.Dm_MelodyGet_Saria", "HavePlayedEvent.SacredForestMeadow_Field_MelodyGet_Saria"),
        "Song from Malon": ("HavePlayedEvent.Dm_MelodyGet_Epona",),
        "Song from Royal Familys Tomb": ("HavePlayedEvent.Dm_MelodyGet_Sun_03",),
        "Song from Windmill": ("HavePlayedEvent.Dm_MelodyGet_Storm",),
        "Sheik in Crater": ("HavePlayedEvent.Dm_MelodyGet_Fire",),
        "King Dodongo": ("HavePlayedEvent.Dm_DeathMtTrail_0025",),
        "Morpha": ("HavePlayedEvent.Dm_Awake_Water_Get",),
        "ToT Reward from Rauru": ("HavePlayedEvent.Dm_SageRoom_0005",),
        "ToT Light Arrows Cutscene": ("HavePlayedEvent.Dm_TimeTemple_0130",),
    }.get(name)
    return bool(proof and all(save.val(flag) == 1 for flag in proof))


def _fixed_for_save(logic, save, items):
    fixed = {}
    for loc, item in logic.fixed.items():
        source = logic.world.loc_name[loc].split(" @ ", 1)[0]
        native = CHESTS.get(source)
        known = [row["flag"] in save.values for row in native] if native else []
        collected = any(save.values.get(row["flag"]) == 1 for row in native) if native else False
        if collected:
            continue
        name = logic.world.items[item]
        # A reachable shelf is not proof of purchase. The inventory above
        # already supplies owned gear. Preserve repeatable "Buy ..." supply
        # rules and non-item events such as the pedestal's Time Travel.
        if source in SHOP_CHECKS and ITEM_DATA.get(name, {}).get("mode") in {"actor", "tiers", "bottle", "bundle"}:
            continue
        # When a native progressive source has no reliable per-source state,
        # an already owned tier may be its reward. Never invent another tier.
        if ITEM_DATA.get(name, {}).get("mode") == "tiers" and items.get(name, 0) and not (known and all(known)):
            continue
        fixed[loc] = item
    return fixed


def _native_key_routes(world, save):
    """The remake's hammer side door spends one currently held Fire key.

    The donor graph reserves the eighth historical key for this optional loop.
    That ordering rejects a valid choice when a player spends an earlier key
    here. Room 15 is immediately beyond the permanent lock, so a saved visit
    also preserves access after that key has been spent. Keep the entrance,
    adult and hammer requirements and leave the separate upper route intact.
    """
    key = world.item_ix.get("Small Key (Fire Temple)")
    hammer = world.item_ix.get("Megaton Hammer")
    if key is None or hammer is None:
        return
    old = ["and", [["h", key, 8], ["h", hammer, 1], ["ageis", "adult"]]]
    ready = (save.count("DungeonInfo.FireTemple.SmallKeyNum") > 0
             or save.val("DungeonRoomStep.FireTemple.DungeonRoom015.BeenInTheRoom") == 1)
    for index, rule in enumerate(world.exit_rule):
        if (world.region_name[world.exit_from[index]] == "Fire Temple Lower"
                and world.region_name[world.exit_to[index]] == "Fire Temple Lower Locked Door"
                and rule == old):
            world.exit_rule[index] = ["and", [ready, ["h", hammer, 1], ["ageis", "adult"]]]


FIELD_SCRUB = "HF Deku Scrub Grotto"
SCRUB_STEPS = ("Time Travel", FIELD_SCRUB + " Adult Visit")


def _unarmed_adult_rules(world):
    """The native melee rule assumes that drawing the sword puts it in the pouch."""
    kokiri = world.item_ix.get("Kokiri Sword")
    if kokiri is None:
        return
    melee = ["or", [["h", kokiri, 1], ["ageis", "adult"]]]

    def restrict(rule):
        if rule == melee:
            return ["and", [["ageis", "child"], ["h", kokiri, 1]]]
        if isinstance(rule, list) and rule[0] in ("and", "or"):
            return [rule[0], [restrict(part) for part in rule[1]]]
        return rule

    # Keep ordinary age conditions intact. Replace only this known shortcut
    # on the tracker's own World without mutating the room's serialized rules.
    world.loc_rule = [restrict(rule) for rule in world.loc_rule]
    world.exit_rule = [restrict(rule) for rule in world.exit_rule]


def _adult_search(logic, save, child, counts, fixed):
    """Track physical time travel independently of AP's conservative victory rules."""
    world = logic.world
    travel = world.item_ix.get("Time Travel")
    used_pedestal = (save.val("HavePlayedEvent.Dm_TimeTemple_0040") == 1
                     or save.val("Market_Child_Firsttime_GotoAdult") == 1
                     or save.val("Sequence_IsChildhood", 1) == 0)
    combined = Search(world, counts)
    if travel is not None:
        # A first trip must be possible from the child side. Starting the
        # adult search first could let an adult-only event unlock itself.
        combined.adult_allowed = used_pedestal or child.cnt[travel] > 0
        if used_pedestal and not child.cnt[travel]:
            # Previously visiting the pedestal remains valid after losing
            # a prerequisite. Only supply the event, never a sword.
            combined.cnt[travel] = 1
    elif logic.master_sword:
        # Older graphs may expose the pedestal route without a travel item.
        combined.adult_allowed = used_pedestal or child.loc_access(logic.raw["master_sword"])
    combined.settle(fixed)
    return combined


def _scrub_child_access(search, loc, save, can_visit):
    """Allow the adult step if it is already done or can be done now."""
    w = search.w
    note = "HaveReadHrlField_Note07"
    secret = "Enemy_Scrub_Business_Secret_Success"
    if not (can_visit or save.val(note) == 1 or save.val(secret) == 1):
        if not (save.has(note) or save.has(secret)):
            return search._test(w.loc_rule[loc], 1, w.loc_region[loc])
        return False
    # Transfer just these two facts into the child rule. The child still
    # needs a route to the grotto and a way to stun the scrub.
    counts = list(search.cnt)
    for name in SCRUB_STEPS:
        i = w.item_ix.get(name)
        if i is not None:
            counts[i] = max(1, counts[i])
    return ev(w.loc_rule[loc], Ctx(counts, 1, 0, w.loc_region[loc], search))


def _goron_pots(result, search, age, save, items):
    """Match the nine placements to the remake's rooms, keeping their AP names."""
    regions = search.w.region_name
    if "Goron City" not in regions:
        return
    child = age == 1
    city = search.reached[age][regions.index("Goron City")] and (child or search.adult_allowed)
    # An adult route through the crater cannot open the child's shutter.
    # Only use songs already in the save, even if a fixed reward is reachable.
    chamber = child and (save.val(DARUNIA_DOOR) == 1 or (
        items.get("Ocarina", 0) > 0 and items.get("Zeldas Lullaby", 0) > 0))
    # The pot behind the cracked walls is named Upper Staircase Pot 3.
    medigoron = (items.get("Progressive Strength Upgrade", 0) > 0 or items.get("Bomb Bag", 0) > 0
                 or (not child and items.get("Megaton Hammer", 0) > 0))
    for name, allowed in (
        ("GC Darunia Pot 1", chamber),
        ("GC Upper Staircase Pot 1", chamber),
        ("GC Upper Staircase Pot 2", chamber),
        ("GC Darunia Pot 2", True),
        ("GC Darunia Pot 3", child),
        ("GC Lower Staircase Pot 2", not child),
        ("GC Lower Staircase Pot 1", True),
        ("GC Medigoron Pot", True),
        ("GC Upper Staircase Pot 3", medigoron),
    ):
        if name in result:
            result[name] = city and allowed


def _access(manifest, save, items):
    raw = manifest.get("access_logic")
    if raw is None:
        return {}, {}, {}, False
    logic = AccessLogic(raw, master_sword=manifest.get("shuffle_master_sword", False))
    if set(logic.routes) != set(manifest["checks"]):
        raise ValueError("The access graph does not cover this room's selected sources.")
    world = logic.world
    _native_key_routes(world, save)
    # The left pot behind the southeast web uses a ranch AP identifier in
    # existing rooms. Borrow only the grotto route, never its pickup flag.
    if COW_GROTTO_LEFT_POT in logic.routes:
        for pot in ("HF Cow Grotto Pot 1", "HF Cow Grotto Pot 2"):
            loc = world.loc_ix.get(pot)
            if loc is not None and world.region_name[world.loc_region[loc]] == "HF Cow Grotto":
                logic.routes[COW_GROTTO_LEFT_POT] = [loc]
                break
    # Room B is the scrub encounter. Its shutter stays open even if the
    # shield used there has since burned away.
    slingshot_room = world.region_name.index(SLINGSHOT_ROOM) if SLINGSHOT_ROOM in world.region_name else None
    if slingshot_room is not None and save.val("InsideTheDekuTree_RoomB_Cleared") == 1:
        for index, dest in enumerate(world.exit_to):
            if dest == slingshot_room and world.region_name[world.exit_from[index]] == "Deku Tree Lobby":
                world.exit_rule[index] = True
    if logic.master_sword and not any(items.get(name) for name in
                                      ("Master Sword", "Biggoron Sword", "Giants Knife", "Megaton Hammer")):
        _unarmed_adult_rules(world)
    from .gtg_maze import apply as native_maze_routes
    maze_routes = native_maze_routes(world, save)
    counts = [0] * len(world.items)
    for item, amount in world.start:
        counts[item] += amount
    for name in logic.names:
        if name in items and name in world.item_ix:
            # Saved counts already include starting gear. A consumed trade
            # item or lost shield must not be recreated by initial defaults.
            # Starting events without a native inventory identity stay seeded.
            counts[world.item_ix[name]] = items[name]
    # The donor graph uses a drop/shop capability for usable Bombchus. When
    # every shop is shuffled, owning native ammunition is also a valid way to
    # perform the Spirit Trial. Seed that capability from actual current stock,
    # without inventing a Buy Bombchu receipt or relying on historical IsGet.
    bombchu = world.item_ix.get("Bombchu Drop")
    if bombchu is not None and save.stock("Item_Bombchu") > 0:
        counts[bombchu] = max(counts[bombchu], 1)
    fixed = _fixed_for_save(logic, save, items)
    child = Search(world, counts)
    child.adult_allowed = False
    child.settle(fixed)
    combined = _adult_search(logic, save, child, counts, fixed)
    can_visit = combined.adult_allowed and all(
        name in world.item_ix and combined.cnt[world.item_ix[name]] > 0 for name in SCRUB_STEPS)
    river_storms = world.region_name.index("ZR Storms Grotto") if "ZR Storms Grotto" in world.region_name else None
    trail_storms = world.region_name.index("DMT Storms Grotto") if "DMT Storms Grotto" in world.region_name else None
    field = world.region_name.index("Hyrule Field") if "Hyrule Field" in world.region_name else None
    field_open = FIELD_GROTTO_COVER in save.actor_keys
    ranch_open = RANCH_GROTTO_COVER in save.actor_keys
    explosives = bool(items.get("Bomb Bag") or save.stock("Item_Bombchu"))
    # A song or instrument reachable in a later search sphere is not yet playable.
    can_play_storms = bool(items.get("Ocarina") and items.get("Song of Storms"))
    field_pool_open = can_play_storms or FIELD_POOL_COVER in save.actor_keys
    scale = items.get("Progressive Scale", 0)

    def reached(search, age):
        # Use the saved equipment rather than rewards reachable later in the
        # search. The laboratory dive challenge has its own gold-only rule.
        pool_bottom = scale >= 2 or (age == 0 and items.get("Iron Boots", 0) > 0)

        def route(name, loc):
            region = world.loc_region[loc]
            if name in FIELD_POOL_CRATES:
                # The ranch labels refer to crates 7.9–8 m below the water
                # in Hyrule Field. Keep each age's original crate rule.
                if age != FIELD_POOL_CRATES[name] or not field_pool_open or not pool_bottom:
                    return False
                if field is None:
                    return None
                region = field
            if name in FIELD_GROTTO_RUPEES:
                # The shallow pool is inside HF Grotto Near Zora River. The
                # lake routes miss the cover, and an opened hole stays usable
                # across ages even after spending the last Bombchu.
                if age == 0 and not search.adult_allowed:
                    return False
                if not (field_open or explosives or (age == 0 and items.get("Megaton Hammer"))):
                    return False
                return search.reached[age][field] if field is not None else None
            if name in DMT_STORMS_RUPEES:
                # All six lie on the same grotto floor in both layouts.
                # Older rooms put five on the trail, two behind child-only bombs.
                if not can_play_storms or (age == 0 and not search.adult_allowed):
                    return False
                return search.reached[age][trail_storms] if trail_storms is not None else None
            # The floor of the bridge pit belongs to the slingshot room.
            # Older room graphs put these plants in the lobby. Keep the
            # original cutting rule after checking the actual room.
            if name in SLINGSHOT_GRASS and world.region_name[region] == "Deku Tree Lobby":
                if slingshot_room is None:
                    return None
                region = slingshot_room
            if not search.reached[age][region] or age == 0 and not search.adult_allowed:
                return False
            # The room graph only checks the child's access to the ranch.
            # All four pots are below a separate breakable cover in the remake.
            if name in RANCH_GROTTO_POTS and (age != 1 or not (ranch_open or explosives)):
                return False
            if loc in maze_routes and maze_routes[loc]["reachable"] is None:
                return None if age == 0 else False
            if name == FIELD_SCRUB and age == 1:
                return _scrub_child_access(search, loc, save, can_visit)
            if name == JABU_SWITCH_CRATE:
                # Room 17's prefab 25e3 checks this when it loads. Standing
                # on the switch can open the door without solving the puzzle.
                if not save.has(JABU_SWITCH_SOLVED):
                    return None
                if save.val(JABU_SWITCH_SOLVED) != 1:
                    return False
            if name == KOKIRI_CENTER_ROCK:
                # KokiriForest_Child_Level_All_02_6960 swaps the NPC's rock for
                # the pickup only when Get_StoneOfForest_IsCompleted_Exp is true.
                if age != 1:
                    return False
                if not save.has(DEKU_QUEST_STEP):
                    return None
                if save.val(DEKU_QUEST_STEP) != COMPLETE:
                    return False
            if name == GRAVEYARD_LEDGE:
                # The child model exists, but only the grown plant carries Link
                # to this ledge. Stock and the ability to plant are insufficient.
                if age != 0:
                    return False
                return save.val(GRAVEYARD_BEAN) == 1 if save.has(GRAVEYARD_BEAN) else None
            if name == "Graveyard Heart Piece Grave Chest" and world.region_name[region] == "Graveyard Heart Piece Grave":
                # The remake chest is already present inside the tomb. Keep the
                # graph's entrance/night requirement, drop the vanilla Sun's Song.
                return True
            # Dampé's global event can leak into the combined child search.
            # Keep the room's own route (including any adult trick settings).
            if name == WINDMILL_LEDGE and age != 0:
                return False
            # Only the child layout has the replacement crate. The maze
            # chests also exist as adult and keep their hammer route.
            if name == "GC Boulder Maze Crate" and age != 1:
                return False
            if name in LAB_POOL and not pool_bottom:
                return False
            if name in LAKE_DIVE and (age != 1 or scale < 1):
                return False
            if name in STORMS_POTS:
                # Older rooms attach all eight underground pots to the river.
                if (age != STORMS_POTS[name] or not can_play_storms
                        or (river_storms is not None and not search.reached[age][river_storms])):
                    return False
            return search._test(world.loc_rule[loc], age, region)
        result = {}
        for name, routes in logic.routes.items():
            values = [route(name, loc) for loc in routes]
            result[name] = True if True in values else None if None in values else False
        _goron_pots(result, search, age, save, items)
        well_water.apply(result, search, age, save, items)
        return result
    as_child, as_adult = reached(child, 1), reached(combined, 0)
    if FIELD_SCRUB in logic.routes:
        # Both maps point to the same sale. An adult can start the quest
        # only if the child can also finish it; never count a second check.
        as_adult[FIELD_SCRUB] = can_visit and as_child[FIELD_SCRUB]
    return as_child, as_adult, reached(combined, 1), True


def _apply_review(locations, review, room_token, save):
    """Apply local player annotations; never turn them into AP completion proof."""
    if review is None or review == {}:
        return
    if (not isinstance(review, dict) or type(review.get("schema")) is not int or review.get("schema") != 1
            or review.get("room_token") != room_token or not isinstance(review.get("locations"), dict)):
        raise ValueError("Invalid tracker review identity.")
    by_id = {str(row["id"]): row for row in locations.values()}
    entries = review["locations"]
    if any(ident not in by_id or not isinstance(entry, dict)
           or entry.get("status") not in ("done", "blocked", "inspect") for ident, entry in entries.items()):
        raise ValueError("Invalid tracker review entries.")
    for ident, entry in entries.items():
        guard = entry.get("while", {})
        if (not isinstance(guard, dict) or len(guard) > 16
                or any(not isinstance(flag, str) or not flag or len(flag) > 256
                       or type(value) is not int or not 0 <= value < 2**32 for flag, value in guard.items())):
            raise ValueError("Invalid tracker review condition.")
        if any(not save.has(flag) or save.val(flag) != value for flag, value in guard.items()):
            continue
        row = by_id[ident]
        if row["checked"]:
            continue
        status = entry["status"]
        row["marked_done"] = status == "done"
        row["review_status"] = status
        row["reason"] = {"done": "player_confirmed_complete", "blocked": "player_confirmed_blocked",
                         "inspect": "completion_needs_review"}[status]
        for field in ("reachable_child", "reachable_adult", "reachable_child_combined"):
            row[field] = None if status == "inspect" else False


def state_from_bytes(data, manifest, session, journal=None, *, caption=None, profile_token=None, review=None):
    """Build a sanitized state without reading or mutating any external state."""
    identities, configured = _validate(manifest, session, profile_token)
    try:
        save = _Save(data)
        items, stats = _inventory(save)
        child, adult, combined_child, has_logic = _access(manifest, save, items)
        journal = {} if journal is None else journal
        if not isinstance(journal, dict):
            raise ValueError()
        saved = journal.get("Locations", [])
        # A victory without checks leaves Go's location slice nil, serialized
        # as null. Other malformed types must still fail validation below.
        if saved is None:
            saved = []
        if not isinstance(saved, list) or any(type(ident) is not int for ident in saved):
            raise ValueError()
        checked = set(saved) & identities.keys()
        for ident, entry in configured.items():
            if any(save.values.get(flag) == 1 for flag in entry["Flags"]):
                checked.add(ident)
        locations = {}
        for ident, name in identities.items():
            done = ident in checked
            visited = not done and _native_consumed(name, save)
            locations[name] = {"id": ident, "enabled": True, "checked": done,
                "marked_done": False, "review_status": "",
                "reachable_child": (False if visited else child.get(name, False)) if has_logic else None,
                "reachable_adult": (False if visited else adult.get(name, False)) if has_logic else None,
                "reachable_child_combined": (False if visited else combined_child.get(name, False)) if has_logic else None,
                "visited_unconfirmed": visited,
                "reason": "native_event_consumed_without_ap_confirmation" if visited else
                    ("native_bean_state_unavailable" if name == GRAVEYARD_LEDGE and has_logic and adult.get(name) is None else
                     "native_quest_state_unavailable" if name in (KOKIRI_CENTER_ROCK, JABU_SWITCH_CRATE) and has_logic and child.get(name) is None else
                     "native_door_state_unavailable" if has_logic and adult.get(name, False) is None else
                     "" if has_logic else "native_access_graph_unavailable")}
        _apply_review(locations, review, manifest["token"], save)
        # Already-generated rooms cannot acquire another AP address. A
        # separate map annotation reads the real chest bit in those rooms.
        # Keep it outside every AP counter, review and network callback.
        local_well = {}
        if (well_water.FRONT in locations and well_water.LEFT not in locations
                and save.has(well_water.LEFT_FLAG)):
            local_well = {"checked": save.val(well_water.LEFT_FLAG) == 1,
                          "reachable": child.get(well_water.LEFT) if has_logic else None}
        age = ("child" if save.val("Sequence_IsChildhood") else "adult") if save.has("Sequence_IsChildhood") else "unknown"
        fingerprint = hashlib.sha256(data + json.dumps([manifest["token"], sorted(checked), caption, review],
                                                       separators=(",", ":")).encode()).hexdigest()
        return {"schema": 1, "room_token": manifest["token"], "room": manifest["room"], "slot": manifest["slot"],
            "player": manifest["player"], "map_name": save.text("Sequence_CurrentBanc", fallback=0x4a6bdb7d),
            "age": age, "position": save.position(), "caption": caption, "fingerprint": fingerprint,
            "items": items, "stats": stats, "locations": locations, "local_well": local_well,
            "entrances": dict(manifest["seed_file"].get("entrances", {})),
            "checked_count": len(checked), "marked_done_count": sum(r["marked_done"] for r in locations.values()),
            "selected_count": len(identities), "logic_available": has_logic}
    except (KeyError, TypeError, ValueError, struct.error, OverflowError):
        raise SnapshotError("The native save or room access data cannot be read safely.") from None


def _json(path, *, missing=None):
    try:
        # Native session/manifest files are local inputs, and can briefly be
        # malformed during replacement. Bound the read before decoding JSON.
        with Path(path).open("rb") as source:
            data = source.read(32 * 1024 * 1024 + 1)
        if len(data) > 32 * 1024 * 1024:
            raise ValueError()
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except FileNotFoundError:
        if missing is not None:
            return missing
        raise SnapshotError("The active room's tracker files are not available yet.", "room_unavailable") from None
    except (OSError, ValueError, TypeError, RecursionError):
        raise SnapshotError("The active room's tracker files cannot be read safely.", "read_error") from None


def _stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _optional_stamp(path):
    try:
        return _stamp(path)
    except FileNotFoundError:
        return None


def _stable(stamps):
    try:
        return all(_optional_stamp(path) == stamp for path, stamp in stamps.items())
    except OSError:
        raise SnapshotError("The tracker files cannot be checked safely.", "read_error") from None


def read_snapshot(base=None, *, profile=None, manifest=None):
    """Read the current profile and uniquely newest native caption, never mtime.

    Explicit profile/manifest paths are useful for isolated copies and testing.
    During an atomic game save, retry a changed caption/selected slot at most
    three times; failures are surfaced so the bridge can mark tracking stale.
    """
    base = Path(base) if base is not None else Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "OOTRR-Archipelago"
    for _ in range(3):
        stamps = {}
        def context_json(path, *, missing=None):
            path = Path(path)
            stamps[path] = _optional_stamp(path)
            return _json(path, missing=missing)
        try:
            if profile is None:
                marker = base / "last-profile.json"
                if not marker.is_file():
                    raise SnapshotError("There is no active native profile yet.", "no_profile")
                root = Path(context_json(marker)["root"])
            else:
                root = Path(profile)
            player_path = manifest if manifest is not None else context_json(base / "outils.json")["manifest"]
            player = context_json(player_path)
            session = context_json(root / "native-session.json")
            _validate(player, session, root.name)
            selected = save_path(root / "user", "auto")
            if selected is None:
                raise SnapshotError("There is no uniquely newest saved game yet.", "save_unavailable")
            caption_path = selected.with_name("caption.sav")
            before = _stamp(caption_path)
            stamps[caption_path] = before
            caption = caption_time(caption_path, before)
            if caption is None:
                raise SnapshotError("The latest native save has no valid caption yet.", "save_unavailable")
            stamps[selected] = _stamp(selected)
            data = selected.read_bytes()
            journal = context_json(root / "native-checks.json", missing={"Locations": []})
            review = context_json(root / "poptracker-review.json", missing={})
            if not _stable(stamps) or save_path(root / "user", "auto") != selected:
                continue
            result = state_from_bytes(data, player, session, journal, caption=caption.isoformat(sep=" "),
                                      profile_token=root.name, review=review)
            # Access evaluation can take longer than the file reads. Recheck
            # the active-room markers too before publishing an older room.
            if _stable(stamps) and save_path(root / "user", "auto") == selected:
                return result
        except (SnapshotError, OSError, KeyError, TypeError, ValueError, struct.error) as error:
            if stamps and not _stable(stamps):
                continue
            if isinstance(error, SnapshotError):
                raise
            raise SnapshotError("The active native save is not available yet.", "read_error") from None
    raise SnapshotError("The game is saving; waiting for a stable snapshot.", "save_changing")
