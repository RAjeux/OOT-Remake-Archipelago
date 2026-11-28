"""Key tracker defaults change independently of native story and save fields."""
import copy
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from oot_rando.formats import byml_codec
from oot_rando.patching.soul_adapter import murmur3
from ootrr_triforce import key_tracker_notifications as tracker


def fixture(enabled=True):
    rows = [dict(Hash=byml_codec.U32(murmur3("Native" + str(index))),
                 DefaultValue=byml_codec.U32(murmur3("NotReady")), SaveFileIndex=index,
                 RawValues=["NotReady", "Ready", "Complete"],
                 Values=[byml_codec.U64(murmur3(step)) for step in ("NotReady", "Ready", "Complete")],
                 ResetTypeValue=8, Native=byml_codec.U64(index))
            for index in range(45)]
    if enabled:
        for name in tracker.FLAGS:
            rows.append(dict(Hash=byml_codec.U32(murmur3(name)),
                             DefaultValue=byml_codec.U32(murmur3("NotReady")), SaveFileIndex=-1,
                             RawValues=list(tracker.STEPS),
                             Values=[byml_codec.U64(murmur3(step)) for step in tracker.STEPS],
                             ResetTypeValue=8, Native="preserve all metadata"))
    return dict(version=7, endian="<", root=dict(Data=dict(Enum=rows,
                Bool=[dict(Hash=byml_codec.U32(42), DefaultValue=False, SaveFileIndex=12)],
                BoolExp=[dict(Hash=byml_codec.U32(43), Values=[[byml_codec.U64(0), byml_codec.U64(42)]])]),
                OtherNativeData=dict(Size=byml_codec.U64(100))))


def raw(document):
    return byml_codec.dump(document)


def rows(document):
    return document["root"]["Data"]["Enum"]


def typed(value):
    if isinstance(value, dict):
        return {key: typed(child) for key, child in value.items()}
    if isinstance(value, list):
        return [typed(child) for child in value]
    return type(value), value


def rest_fixture():
    return b"RESTBL" + struct.pack("<IIIIII", 1, 160, 1, 0,
        zlib.crc32(tracker.TABLE.removesuffix(".zs").encode()), 16384)


class KeyTrackerNotificationTests(unittest.TestCase):
    def test_only_nine_unsigned_defaults_change_all_other_data_and_types_survive(self):
        document = fixture()
        before = copy.deepcopy(document)
        after, count = tracker.patch_key_tracker_notifications(raw(document))
        actual = byml_codec.load(after)
        expected = copy.deepcopy(document)
        for row in rows(expected)[45:]:
            row["DefaultValue"] = byml_codec.U32(murmur3("Tracking"))
        self.assertEqual(count, 9)
        self.assertEqual(document, before)
        self.assertEqual(actual, expected)
        self.assertEqual(typed(actual), typed(expected))
        self.assertEqual(rows(actual)[:45], rows(before)[:45])
        self.assertEqual(murmur3("Tracking"), 3959488082)
        self.assertEqual(murmur3("NotReady"), 1471695344)
        for row in rows(actual)[45:]:
            self.assertIs(type(row["DefaultValue"]), byml_codec.U32)
            self.assertIs(type(row["Hash"]), byml_codec.U32)
            self.assertTrue(all(type(value) is byml_codec.U64 for value in row["Values"]))
            self.assertEqual(row["SaveFileIndex"], -1)
            self.assertEqual(row["ResetTypeValue"], 8)

    def test_already_fixed_and_partly_fixed_compatible_tables_are_idempotent(self):
        document = fixture()
        for row in rows(document)[45:49]:
            row["DefaultValue"] = byml_codec.U32(murmur3("Tracking"))
        once, count = tracker.patch_key_tracker_notifications(raw(document))
        self.assertEqual(count, 5)
        self.assertEqual(tracker.patch_key_tracker_notifications(once), (once, 0))

    def test_disabled_tracker_and_unrelated_tracking_enums_preserve_exact_bytes(self):
        document = fixture(False)
        rows(document).append(dict(Hash=byml_codec.U32(murmur3("OtherModTracking")),
                                   DefaultValue=byml_codec.U32(1), SaveFileIndex=1,
                                   RawValues=list(tracker.STEPS), Values=[byml_codec.U64(1)]))
        before = raw(document)
        self.assertEqual(tracker.patch_key_tracker_notifications(before), (before, 0))

    def test_partial_duplicate_unknown_saved_or_malformed_tracker_is_rejected(self):
        variants = []
        document = fixture(); rows(document).pop(); variants.append(document)
        document = fixture(); rows(document).append(copy.deepcopy(rows(document)[-1])); variants.append(document)
        document = fixture(); rows(document)[-1]["Hash"] = byml_codec.U32(murmur3("Unknown")); variants.append(document)
        document = fixture(); rows(document)[-1]["Hash"] = int(rows(document)[-1]["Hash"]); variants.append(document)
        document = fixture(); rows(document)[-1]["Hash"] = [1]; variants.append(document)
        document = fixture(); rows(document)[-1]["SaveFileIndex"] = 0; variants.append(document)
        document = fixture(); rows(document)[-1]["RawValues"].reverse(); variants.append(document)
        document = fixture(); rows(document)[-1]["Values"][1] = byml_codec.U64(123); variants.append(document)
        document = fixture(); rows(document)[-1]["Values"][1] = byml_codec.U32(murmur3("Ready")); variants.append(document)
        document = fixture(); rows(document)[-1]["DefaultValue"] = byml_codec.U32(murmur3("Complete")); variants.append(document)
        document = fixture(); rows(document)[-1]["DefaultValue"] = byml_codec.U64(murmur3("NotReady")); variants.append(document)
        document = fixture(); del rows(document)[-1]["SaveFileIndex"]; variants.append(document)
        for number, document in enumerate(variants):
            before = raw(document)
            with self.subTest(number=number), self.assertRaises(ValueError):
                tracker.patch_key_tracker_notifications(before)
            self.assertEqual(raw(document), before)


class StagedKeyTrackerNotificationTests(unittest.TestCase):
    class Codec:
        def __init__(self, _): pass
        def decode(self, value): return value
        def encode(self, value, _): return value

    def stage(self, folder, document=None):
        romfs = Path(folder) / "original"
        mod = Path(folder) / "stage/Archipelago/romfs"
        if document is not None:
            dictionary = romfs / "Pack/ZsDic.pack.zs"
            dictionary.parent.mkdir(parents=True)
            dictionary.write_bytes(b"dictionary")
            target = mod / tracker.TABLE
            target.parent.mkdir(parents=True)
            target.write_bytes(raw(document))
            original = romfs / tracker.TABLE
            original.parent.mkdir(parents=True)
            original.write_bytes(b"original game data must not change")
        return romfs, mod

    def test_staging_is_idempotent_preserves_originals_and_never_touches_quests(self):
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder, fixture())
            resource = romfs / tracker.REST
            resource.parent.mkdir(parents=True)
            resource.write_bytes(rest_fixture())
            with patch("ootrr_triforce.mod_codec.Codec", self.Codec):
                result = tracker.prepare_key_tracker_notifications(romfs, mod)
                self.assertEqual(result["defaults"], 9)
                first = {path.relative_to(mod).as_posix(): path.read_bytes()
                         for path in mod.rglob("*") if path.is_file()}
                self.assertEqual(set(first) - {tracker.TABLE, tracker.REST}, set())
                self.assertEqual(tracker.prepare_key_tracker_notifications(romfs, mod),
                                 dict(version=1, defaults=0, files=0, allocations=0))
                self.assertEqual({path.relative_to(mod).as_posix(): path.read_bytes()
                                  for path in mod.rglob("*") if path.is_file()}, first)
            self.assertEqual((romfs / tracker.TABLE).read_bytes(), b"original game data must not change")
            self.assertEqual(resource.read_bytes(), rest_fixture())

    def test_missing_staged_table_reads_no_game_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder)
            with patch("ootrr_triforce.mod_codec.Codec") as codec:
                self.assertEqual(tracker.prepare_key_tracker_notifications(romfs, mod),
                                 dict(version=1, defaults=0, files=0, allocations=0))
                codec.assert_not_called()
            self.assertFalse(romfs.exists())
            self.assertFalse(mod.exists())

    def test_disabled_tracker_needs_no_resource_size_table_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder, fixture(False))
            before = (mod / tracker.TABLE).read_bytes()
            with patch("ootrr_triforce.mod_codec.Codec", self.Codec):
                self.assertEqual(tracker.prepare_key_tracker_notifications(romfs, mod)["files"], 0)
            self.assertEqual((mod / tracker.TABLE).read_bytes(), before)
            self.assertFalse((mod / tracker.REST).exists())

    def test_legacy_game_data_without_enum_reads_no_other_resources_and_is_unchanged(self):
        document = fixture(False)
        del document["root"]["Data"]["Enum"]
        before = raw(document)
        self.assertEqual(tracker.patch_key_tracker_notifications(before), (before, 0))
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder, document)
            with patch("ootrr_triforce.mod_codec.Codec", self.Codec):
                self.assertEqual(tracker.prepare_key_tracker_notifications(romfs, mod),
                                 dict(version=1, defaults=0, files=0, allocations=0))
            self.assertEqual((mod / tracker.TABLE).read_bytes(), before)
            self.assertEqual([path.relative_to(mod).as_posix() for path in mod.rglob("*") if path.is_file()],
                             [tracker.TABLE])
            self.assertEqual((romfs / tracker.TABLE).read_bytes(), b"original game data must not change")

    def test_invalid_last_row_fails_before_any_resource_write(self):
        document = fixture()
        rows(document)[-1]["SaveFileIndex"] = 0
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder, document)
            before = (mod / tracker.TABLE).read_bytes()
            with patch("ootrr_triforce.mod_codec.Codec", self.Codec), self.assertRaises(ValueError):
                tracker.prepare_key_tracker_notifications(romfs, mod)
            self.assertEqual((mod / tracker.TABLE).read_bytes(), before)
            self.assertFalse((mod / tracker.REST).exists())

    def test_serialized_growth_is_reserved_and_every_encoding_precedes_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            romfs, mod = self.stage(folder, fixture())
            before = (mod / tracker.TABLE).read_bytes()
            resource = romfs / tracker.REST
            resource.parent.mkdir(parents=True)
            resource.write_bytes(rest_fixture())
            real_patch = tracker.patch_key_tracker_notifications
            def larger(value):
                result, count = real_patch(value)
                return result + bytes(len(value) + 32 - len(result)), count
            class FailingCodec(self.Codec):
                def encode(self, value, template):
                    if template.startswith(b"RESTBL"):
                        raise ValueError("Compression failed before commit")
                    return value
            with patch("ootrr_triforce.mod_codec.Codec", FailingCodec), \
                    patch.object(tracker, "patch_key_tracker_notifications", side_effect=larger), \
                    self.assertRaisesRegex(ValueError, "before commit"):
                tracker.prepare_key_tracker_notifications(romfs, mod)
            self.assertEqual((mod / tracker.TABLE).read_bytes(), before)
            self.assertFalse((mod / tracker.REST).exists())
            with patch("ootrr_triforce.mod_codec.Codec", self.Codec), \
                    patch.object(tracker, "patch_key_tracker_notifications", side_effect=larger):
                result = tracker.prepare_key_tracker_notifications(romfs, mod)
            self.assertEqual(result, dict(version=1, defaults=9, files=2, allocations=1))
            self.assertEqual(struct.unpack_from("<I", (mod / tracker.REST).read_bytes(), 26)[0], 20480)


if __name__ == "__main__":
    unittest.main()
