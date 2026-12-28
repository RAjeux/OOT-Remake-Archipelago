"""Use the moat's native light and ripples without drawing an ocarina."""
import hashlib
import struct


DONOR = "Obj_Ocarina_Time_A_01"
USER = "Obj_AP_WaterGlint_001"
_SHA256 = "c77a37025dd2f3992ffd0f34033fbcde51d23fde8ce455bc50bc8141875dc201"

# PtclBin is an aligned BYML binary. All VFX3 pointers below are relative
# to the start of its BFFH, including those into the shared string pool.
_BFFH = 0x1000
_RAY = 0x11E8
_EMITTERS = 0x255F0


def _resource_name(user):
    return f"{user}.Nin_Ounce_NVN2.vsetb.byml/{user}.bvres\0".encode("ascii")


def glow_effect(raw):
    """Return a private effect with the original ELink keys and binary layout."""
    if hashlib.sha256(raw).hexdigest() != _SHA256:
        raise ValueError("Unsupported native moat effect.")

    def name_at(offset):
        start = _BFFH + struct.unpack_from("<Q", raw, _BFFH + offset)[0]
        return raw[start:raw.index(b"\0", start)]

    if (raw[:4] != b"YB\x05\0" or raw[_BFFH:_BFFH + 4] != b"BFFH"
            or name_at(_RAY) != b"Obj_Ocarina_Wait_RayShaft_00"
            or struct.unpack_from("<QII", raw, _BFFH + _RAY + 8) != (_EMITTERS, 5, 8)):
        raise ValueError("Unexpected moat effect emitter table.")
    offsets = struct.unpack_from("<5Q", raw, _BFFH + _EMITTERS)
    if tuple(map(name_at, offsets)) != (b"Pointlight", b"Cover", b"magic", b"Glow", b"Ripple"):
        raise ValueError("Unexpected moat effect emitters.")
    source, target = _resource_name(DONOR), _resource_name(USER)
    if len(source) != len(target) or raw.count(source) != 1:
        raise ValueError("Unexpected moat effect resource name.")
    result = bytearray(raw.replace(source, target))

    # Cover and magic both use Shape_Ocarina_Time_Mesh_00. Keep every pointer
    # slot valid for relocation, putting those two past the active count.
    point, cover, magic, glow, ripple = offsets
    struct.pack_into("<5Q", result, _BFFH + _EMITTERS, point, glow, ripple, cover, magic)
    struct.pack_into("<I", result, _BFFH + _RAY + 16, 3)
    return bytes(result)
