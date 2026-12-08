"""Notices of the software RoomKit UI runs on, for the About page.

An installed app reads them from the packages of its environment. A built app
carries those packages without their metadata: ``scripts/write_notices.py``
collects the notices before the build, into ``third_party.json``, and the app
reads that file instead.
"""

from __future__ import annotations

import json
import sysconfig
from dataclasses import asdict, dataclass
from importlib.metadata import Distribution, distributions
from pathlib import Path, PurePath
from platform import python_version

_HERE = Path(__file__).parent
_TEXTS = _HERE / "licenses"
BUNDLED = _HERE / "third_party.json"

_TEXT_NAMES = ("license", "licence", "notice", "copying", "thirdpartynotices")
# The app itself, and what builds it without being in it.
_LEFT_OUT = {"roomkit-ui", "pip", "pyinstaller", "pyinstaller-hooks-contrib", "altgraph"}
_QT = {"pyside6", "pyside6-addons", "pyside6-essentials", "shiboken6"}
# Wheels that publish no text of their own, by what their metadata names.
_STANDARD = {"apache": "Apache-2.0.txt"}


@dataclass(frozen=True)
class Notice:
    name: str
    version: str
    license: str
    text: str


def notices() -> list[Notice]:
    """What this app runs on, in alphabetical order."""
    if BUNDLED.is_file():
        return [Notice(**entry) for entry in json.loads(BUNDLED.read_text(encoding="utf-8"))]
    return collect()


def collect() -> list[Notice]:
    """The notices of this environment's packages and of what they contain."""
    found = {_key(notice.name): notice for notice in _embedded()}
    for distribution in distributions():
        name = distribution.metadata["Name"] or ""
        if name and _key(name) not in _LEFT_OUT:
            found.setdefault(_key(name), _notice(name, distribution))
    return sorted(found.values(), key=lambda notice: notice.name.lower())


def write(path: Path = BUNDLED) -> int:
    """Collect into *path*, for a build; returns how many there are."""
    entries = [asdict(notice) for notice in collect()]
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return len(entries)


def _key(name: str) -> str:
    return name.lower().replace("_", "-")


def _standard(*names: str) -> str:
    return "\n\n".join((_TEXTS / name).read_text(encoding="utf-8").strip() for name in names)


def _embedded() -> list[Notice]:
    """What comes inside a package or this app's sources, under its own terms."""
    stdlib = Path(sysconfig.get_path("stdlib"))
    python = next(
        (p for p in (stdlib / "LICENSE.txt", stdlib.parent / "LICENSE") if p.is_file()), None
    )
    return [
        Notice(
            "eSpeak NG (in sherpa-onnx)",
            "",
            "GPL-3.0-or-later",
            "Source: https://github.com/espeak-ng/espeak-ng\n\n" + _standard("GPL-3.0.txt"),
        ),
        Notice("Heroicons", "", "MIT", _standard("heroicons.txt")),
        Notice("PortAudio (in sounddevice)", "", "MIT", _standard("portaudio.txt")),
        Notice(
            "Python",
            python_version(),
            "PSF-2.0",
            python.read_text(encoding="utf-8")
            if python
            else "https://docs.python.org/3/license.html",
        ),
        Notice(
            "WebRTC audio processing (in aec-audio-processing)",
            "",
            "BSD-3-Clause",
            _standard("webrtc-audio-processing.txt"),
        ),
    ]


def _notice(name: str, distribution: Distribution) -> Notice:
    license_name = _license_name(distribution)
    if _key(name) in _QT:
        text = (
            "Qt for Python, used unmodified under the GNU Lesser General Public License, "
            "version 3. Source: https://code.qt.io/cgit/pyside/pyside-setup.git\n\n"
            + _standard("LGPL-3.0.txt", "GPL-3.0.txt")
        )
    else:
        text = _published_text(distribution) or _fallback_text(distribution, license_name)
    return Notice(name, distribution.version, license_name, text)


def _license_name(distribution: Distribution) -> str:
    metadata = distribution.metadata
    if expression := metadata.get("License-Expression"):
        return expression
    classifiers = [
        value.rsplit("::", 1)[-1].strip()
        for value in metadata.get_all("Classifier") or []
        if value.startswith("License ::") and not value.endswith("OSI Approved")
    ]
    # Some packages put the whole text in License: its first line names it.
    first_line = (metadata.get("License") or "").strip().partition("\n")[0]
    return ", ".join(classifiers) or first_line[:80] or "See the project"


def _published_text(distribution: Distribution) -> str:
    texts = []
    for file in distribution.files or []:
        stem = PurePath(file).name.lower().replace("_", "").replace("-", "")
        if stem.startswith(_TEXT_NAMES) and not stem.endswith((".py", ".pyc", ".pyi")):
            path = Path(str(distribution.locate_file(file)))
            if path.is_file():
                texts.append(path.read_text(encoding="utf-8", errors="replace").strip())
    return "\n\n".join(dict.fromkeys(texts))


def _fallback_text(distribution: Distribution, license_name: str) -> str:
    metadata = distribution.metadata
    author = metadata.get("Author") or metadata.get("Author-email") or ""
    links = [metadata.get("Home-page") or "", *(metadata.get_all("Project-URL") or [])]
    lines = [line for line in (f"License: {license_name}", author, *links) if line]
    standard = next((f for key, f in _STANDARD.items() if key in license_name.lower()), None)
    return "\n".join(lines) + (f"\n\n{_standard(standard)}" if standard else "")
