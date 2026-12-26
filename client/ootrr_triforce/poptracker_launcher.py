"""Launch the bundled read-only tracker tools from source or the frozen app."""
import importlib
import logging
from pathlib import Path
import sys

from .app_runtime import resource_root
from .i18n import tr


class TrackerError(RuntimeError):
    @property
    def public_message(self):
        return tr('PopTracker could not be opened. Check its executable and try again.')


def _tools():
    directory = resource_root() / 'tools'
    if not (directory / 'poptracker.py').is_file():
        directory = Path(__file__).resolve().parents[2] / 'tools'
    if not (directory / 'poptracker.py').is_file():
        raise TrackerError('Bundled tracker tools are missing.')
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
    return importlib.import_module('poptracker')


def find_executable():
    try:
        return _tools().find_poptracker()
    except (RuntimeError, ImportError, OSError):
        return None


def resume_bridge(base):
    """Reconnect an existing tracker setup without opening or updating the pack."""
    try:
        # Older launchers already left this file on the first UAT launch.
        # Leave port 65399 free for users who never used this host's tracker.
        if (Path(base) / 'poptracker' / 'bridge.log').is_file():
            _tools().start_bridge(base=base)
    except Exception as error:
        # Zelda has already launched. An occupied UAT port must not turn a
        # successful game launch into a failure or expose private profile data.
        logging.getLogger(__name__).warning("Could not resume PopTracker UAT (%s).", type(error).__name__)


def launch(base=None, executable=None, variant='auto'):
    try:
        args = ['--launch', '--variant', variant]
        if base is not None:
            args.extend(('--base', str(base)))
        if executable is not None:
            args.extend(('--poptracker', str(executable)))
        result = _tools().main(args)
        if result != 0:
            raise TrackerError('The tracker launcher did not finish.')
        return {'opened': True}
    except TrackerError:
        raise
    except Exception as error:
        raise TrackerError('Tracker preparation or launch failed.') from error


def verify_resources():
    """Smoke-test embedded data and image dependencies without a game/profile."""
    import json
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    import texture2ddecoder
    tools = _tools()
    pack = tools.PACK
    metadata = json.loads((pack / 'manifest.json').read_text(encoding='utf-8'))
    assert metadata['package_uid'] == 'ootrr_remake_ap'
    assert (pack / 'data/locations.json').is_file()
    assert (pack / 'scripts/init.lua').is_file() or (pack / 'scripts/helpers.lua').is_file()
    from poptracker_map_data import ADDITIONAL_SOURCE, SOURCE, TARGETS
    from build_poptracker import ROOT
    assert SOURCE.is_file() and ADDITIONAL_SOURCE.is_file() and TARGETS.is_file()
    assert (ROOT / 'moteur/ootrr-ap/data/locations.json').is_file()
    return True
