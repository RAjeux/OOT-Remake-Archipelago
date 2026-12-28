"""Verify the private underwater effect preserves native resource offsets."""
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from ootrr_triforce import app_runtime
from ootrr_triforce.mod_codec import Codec
from ootrr_triforce.water_glow_effect import DONOR, USER, glow_effect


class WaterGlowEffectTests(unittest.TestCase):
    def test_unknown_donor_is_rejected_before_reading_pointers(self):
        for raw in (b"", b"YB\x05\0" + bytes(0x1000) + b"BFFH"):
            with self.assertRaises(ValueError):
                glow_effect(raw)

    @unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                         "requires native v1.1.1 resources")
    def test_only_the_two_ocarina_mesh_emitters_are_removed(self):
        game = Path(os.environ["OOTRR_ROMFS"])
        with patch.object(app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"])):
            codec = Codec((game / "Pack/ZsDic.pack.zs").read_bytes())
        path = game / f"Effect/{DONOR}.Nin_Ounce_NVN2.vsetb.byml.zs"
        frame = path.read_bytes()
        raw = codec.decode(frame)
        out = glow_effect(raw)
        self.assertEqual(len(raw), len(out))
        self.assertTrue(codec.decode(codec.encode(out, frame)) == out)
        self.assertEqual(out.count(USER.encode()), 2)
        self.assertNotIn(DONOR.encode(), out)

        # Follow the v1.1.1 PtclBin and VFX3 descriptors independently of the
        # patcher's offsets. The first two sets are the get effect and bubbles.
        base = raw.index(b"BFFH")
        self.assertEqual(struct.unpack_from("<II", raw, base - 8), (0xF0451, 0x1000))
        sets, count, stride = struct.unpack_from("<QII", raw, base + 0x1030)
        self.assertEqual((count, stride), (3, 104))

        def name(offset):
            start = base + struct.unpack_from("<Q", out, base + offset)[0]
            return out[start:out.index(b"\0", start)]

        self.assertEqual([name(sets + i * stride) for i in range(count)],
                         [b"Obj_Ocarina_Get_00", b"Obj_BottleLetter_Bubble_00", b"Obj_Ocarina_Wait_RayShaft_00"])
        ray = base + sets + 2 * stride
        table, active, width = struct.unpack_from("<QII", out, ray + 8)
        self.assertEqual((table, active, width), (0x255F0, 3, 8))
        original = struct.unpack_from("<5Q", raw, base + table)
        slots = struct.unpack_from("<5Q", out, base + table)
        self.assertCountEqual(slots, original)
        self.assertEqual([name(p) for p in slots[:active]], [b"Pointlight", b"Glow", b"Ripple"])
        self.assertEqual([name(p) for p in slots[active:]], [b"Cover", b"magic"])
        # Cover and magic use the same particle mesh. Glow uses the same
        # octagonal plane as both of the native bubbles.
        for reference in (0x2A0F0, 0x2D880, 0x312A8, 0x1DED8, 0x250F0):
            self.assertEqual(name(reference), b"ParticleMesh")
        self.assertEqual(name(0x2A0F0 - 8), name(0x2D880 - 8))
        self.assertNotEqual(name(0x2A0F0 - 8), name(0x312A8 - 8))
        self.assertEqual(name(0x312A8 - 8), name(0x1DED8 - 8))
        self.assertEqual(name(0x312A8 - 8), name(0x250F0 - 8))

        restored = bytearray(out.replace(USER.encode(), DONOR.encode()))
        struct.pack_into("<5Q", restored, base + table, *original)
        struct.pack_into("<I", restored, ray + 16, 5)
        self.assertTrue(restored == raw)
        with self.assertRaises(ValueError):
            glow_effect(out)


if __name__ == "__main__":
    unittest.main()
