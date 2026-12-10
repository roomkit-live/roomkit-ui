"""roomkit-ui, the former name, as the package that installs roomkit-assistant.

``packaging/roomkit-ui`` is published by hand: what keeps it right is here.
An install made as roomkit-ui takes it as an update with the extras it had,
so it must offer each extra the app has, and lead to the same one.
"""

import tomllib
from pathlib import Path

from roomkit_assistant.updates import final_version

ROOT = Path(__file__).resolve().parent.parent


def _project(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))["project"]


APP = _project(ROOT / "pyproject.toml")
FORMER = _project(ROOT / "packaging" / "roomkit-ui" / "pyproject.toml")


def test_it_offers_every_extra_of_the_app_and_each_leads_to_the_same():
    floor = FORMER["version"]
    app_extras = set(APP["optional-dependencies"]) - {"dev"}

    assert set(FORMER["optional-dependencies"]) == app_extras
    for extra, requirements in FORMER["optional-dependencies"].items():
        assert requirements == [f"roomkit-assistant[{extra}]>={floor}"]
    assert FORMER["dependencies"] == [f"roomkit-assistant>={floor}"]


def test_it_is_newer_than_the_last_roomkit_ui_release():
    """An older or equal version is no update to an install made as roomkit-ui."""
    assert final_version(FORMER["version"]) > (0, 5, 0)


def test_its_command_and_the_apps_alias_start_the_same_app():
    assert FORMER["scripts"] == {"roomkit-ui": "roomkit_assistant.app:main"}
    assert APP["scripts"] == {
        "roomkit-assistant": "roomkit_assistant.app:main",
        "roomkit-ui": "roomkit_assistant.app:main",
    }
