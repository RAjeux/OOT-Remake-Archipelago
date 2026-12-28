"""The player file selects one cosmetic variant, independently of the launcher."""
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce import container_colors as colors, container_models as models
from ootrr_triforce import medallions, network_rewards, player
from ootrr_triforce.network_catalog import SOURCES
from ootrr_triforce.network_containers import CLASSES


def sources(kinds):
    names = [next(name for name, row in SOURCES.items()
                  if row["kind"] == "container" and row["native_kind"] == kind) for kind in kinds]
    roster = {name: dict(item="Gem", player="Ami", local=False) for name in names}
    return roster, dict(network_sources_schema=2, network_sources={n: SOURCES[n] for n in names})


class ContainerColorTests(unittest.TestCase):
    def test_player_file_is_authoritative_and_legacy_files_default_off(self):
        with ZipFile(ROOT / "tests/fixtures/neutre/salle-test.zip") as archive:
            data = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith(".apootrr"))))
        data.pop("container_colors", None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "player.apootrr"
            for fields, expected in (({}, False), ({"container_colors": True}, True),
                                     ({"container_colors": False}, False)):
                path.write_text(json.dumps({**data, **fields}), encoding="utf-8")
                parsed = player.read_manifest(path)
                self.assertEqual(parsed["token"], data["token"])
                runtime = dict(container_colors=not expected)
                prepared = player.preparation_settings(runtime, parsed)
                self.assertEqual("container_colors" in prepared, "container_colors" in fields)
                self.assertIs(prepared.get("container_colors", False), expected)
                self.assertIs(runtime["container_colors"], not expected)
            for value in (1, "true", None, [], {}):
                path.write_text(json.dumps(dict(data, container_colors=value)), encoding="utf-8")
                with self.assertRaises(ValueError):
                    player.read_manifest(path)

    def test_only_enabled_players_color_the_registered_drops_after_respawn(self):
        roster, settings = sources(CLASSES)
        expected = network_rewards.source_records(roster, settings)
        self.assertEqual(set(models.MODELS), set.union(*(CLASSES[k] for k in colors.KINDS)))
        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(io.StringIO()))
            for method in ("engine.run_engine", "ground_medals.prepare_ground_medals",
                           "network_containers.prepare_network_containers",
                           "network_containers.prepare_network_presence",
                           "network_flows.prepare_flow_rewards"):
                stack.enter_context(patch("ootrr_triforce." + method))
            stack.enter_context(patch("ootrr_triforce.ap_skulls.prepare_pickup_callbacks",
                                      return_value={"effects": {}}))
            steps = []
            stack.enter_context(patch("ootrr_triforce.container_respawn.prepare_respawn",
                                      side_effect=lambda *_: steps.append("holders")))
            paint = stack.enter_context(patch.object(colors, "prepare_colors",
                                                     side_effect=lambda *_: steps.append("tint")))
            for choice in ({}, {"container_colors": False}, {"container_colors": True}):
                network_rewards.prepare_network_rewards("game", "stage", roster, {**settings, **choice})
            self.assertEqual(steps, ["holders", "holders", "holders", "tint"])
            paint.assert_called_once_with("game", "stage", expected)

    def test_cache_can_switch_back_to_plain_without_reusing_colored_resources(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            (root / "mods/Archipelago/romfs").mkdir(parents=True)
            plain = dict(romfs=tmp, _seed_settings={"same": "settings"})
            with patch.object(medallions, "localize_mod") as generate:
                first = medallions.prepare(root, plain, {}, {})
                tinted = medallions.prepare(root, dict(plain, container_colors=True), {}, {})
                restored = medallions.prepare(root, dict(plain, container_colors=False), {}, {})
            self.assertNotEqual(first, tinted)
            self.assertEqual(first, restored)
            self.assertEqual(generate.call_count, 2)

    def test_no_work_for_empty_selection_or_hives(self):
        records = network_rewards.source_records(*sources(["beehive"]))
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected resource access")):
            self.assertEqual(colors.prepare_colors(".", ".", records), 0)
            self.assertEqual(colors.prepare_colors(".", ".", []), 0)


if __name__ == "__main__":
    unittest.main()
