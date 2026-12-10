"""Agent Skills: where sources live on disk, discovery, and the registry.

Fetching sources is apart: git clones in ``skill_git``, skills.sh
well-known installs in ``skill_well_known``.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from roomkit_assistant.paths import data_dir

if TYPE_CHECKING:
    from roomkit.skills import Skill, SkillMetadata, SkillRegistry

logger = logging.getLogger(__name__)

# Anything but letters, digits, ".", "_", "-" — a backslash included, which
# Windows reads as a path separator.
_UNSAFE_SEGMENT_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------------------
# Directory helpers
# ---------------------------------------------------------------------------


def get_skills_dir() -> Path:
    """Return the base skills directory, creating it if needed."""
    base = data_dir() / "skills"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_repos_dir() -> Path:
    """Return the directory for cloned git repos."""
    d = get_skills_dir() / "repos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_dir_segment(value: str) -> str:
    """Return a deterministic filesystem segment for marketplace-owned folders."""
    value = value.strip().lower()
    sanitized = re.sub(r"[^a-z0-9._-]+", "-", value).strip(".-")
    return sanitized[:96] or "unknown"


def well_known_skill_dir(source: str, skill_name: str) -> Path:
    """Return the local install directory for a skills.sh well-known skill."""
    return (
        get_skills_dir()
        / "well-known"
        / f"{_safe_dir_segment(source)}--{_safe_dir_segment(skill_name)}"
    )


def repo_dir_name(url: str) -> str:
    """Convert a git URL to a directory name: ``org--repo``.

    Handles both HTTPS (``https://github.com/org/repo``) and SSH
    (``git@github.com:org/repo.git``) URLs.
    """
    raw = url.strip()
    # SSH URLs: git@host:org/repo.git → extract the path after ':'
    if ":" in raw and not raw.startswith(("http://", "https://", "/")):
        raw = raw.split(":", 1)[1]
    else:
        raw = urlparse(raw).path
    raw = raw.rstrip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]
    # One path segment each, never "." or "..": the name is joined under the
    # repos directory, which a clone replaces and discovery scans.
    parts = [_UNSAFE_SEGMENT_CHARS.sub("-", p) for p in raw.split("/")]
    parts = [p for p in parts if p not in ("", ".", "..")]
    if len(parts) >= 2:
        return f"{parts[-2]}--{parts[-1]}"
    if parts:
        return parts[-1]
    return f"repo-{hashlib.sha256(url.encode()).hexdigest()[:8]}"


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def _resolve_source_path(source: dict) -> Path | None:
    """Resolve the filesystem path for a skill source."""
    src_type = source.get("type", "")
    if src_type == "git":
        url = source.get("url", "")
        if not url:
            return None
        dest = get_repos_dir() / repo_dir_name(url)
        return dest if dest.exists() else None
    if src_type == "local":
        p = Path(source.get("path", ""))
        return p if p.is_dir() else None
    return None


def _find_skill_dirs(root: Path) -> list[Path]:
    """Recursively find all directories containing a SKILL.md file."""
    results: list[Path] = []
    for md in root.rglob("[Ss][Kk][Ii][Ll][Ll].[Mm][Dd]"):
        if md.is_file():
            results.append(md.parent)
    return results


def _text(value: str | list[str] | None) -> str:
    """A frontmatter value as text: a YAML list where text belongs is joined,
    as roomkit's strict parser does."""
    if isinstance(value, list):
        return ", ".join(value)
    return value or ""


def _read_lenient(skill_dir: Path) -> Skill | None:
    """The skill of *skill_dir*, its folder's name apart.

    roomkit wants a skill's folder named like the skill.  A marketplace install
    (``<source>--<skill>``), a repository that is one skill (``org--repo``) and
    many imported folders are named otherwise.  None when SKILL.md has no name
    or no description.
    """
    from roomkit.skills import Skill, SkillMetadata, parse_frontmatter
    from roomkit.skills.parser import find_skill_md  # TODO(roomkit): not exported yet

    root = skill_dir.resolve()
    md_path = find_skill_md(root)
    # As roomkit's parser: a link out of the folder is not the skill's text.
    if md_path is None or not md_path.resolve().is_relative_to(root):
        return None
    data, instructions = parse_frontmatter(md_path.read_text(encoding="utf-8"))
    name = _text(data.get("name"))
    description = _text(data.get("description"))
    if not name or not description:
        return None
    known = {"name", "description", "license", "compatibility", "allowed_tools"}
    metadata = SkillMetadata(
        name=name,
        description=description,
        license=_text(data.get("license")) or None,
        compatibility=_text(data.get("compatibility")) or None,
        allowed_tools=data.get("allowed_tools"),
        extra_metadata={k: _text(v) for k, v in data.items() if k not in known},
    )
    return Skill(metadata=metadata, instructions=instructions, path=root)


def discover_all_skills(
    sources: list[dict],
) -> list[tuple[SkillMetadata, Path, str]]:
    """Discover all skills from configured sources.

    Recursively scans each source for directories containing SKILL.md,
    then parses metadata from each.  This handles repos that nest skills
    in subdirectories (e.g. ``plugins/<name>/skills/<skill>/``).

    Uses ``parse_skill_metadata`` directly (no ``register()``) so the
    framework doesn't emit "Registered skill" logs during browsing.

    Returns a list of ``(SkillMetadata, skill_path, source_label)`` tuples.
    Invalid skills are logged and skipped.
    """
    from roomkit.skills.parser import parse_skill_metadata  # TODO(roomkit): not exported yet

    results: list[tuple[SkillMetadata, Path, str]] = []
    for source in sources:
        src_type = source.get("type", "")
        raw_label = source.get("label", source.get("url", source.get("path", "unknown")))
        if src_type == "git":
            label = f"git \u00b7 {raw_label}"
        elif src_type == "local":
            label = f"local \u00b7 {raw_label}"
        else:
            label = raw_label
        root = _resolve_source_path(source)
        if root is None:
            continue
        for skill_dir in _find_skill_dirs(root):
            meta: SkillMetadata | None
            try:
                meta = parse_skill_metadata(skill_dir)
            except Exception:
                # Strict parse failed; try lenient parsing for slug/name mismatches.
                try:
                    skill = _read_lenient(skill_dir)
                except Exception:
                    skill = None
                if skill is None:
                    logger.debug("Skipping invalid skill in %s", skill_dir, exc_info=True)
                    continue
                meta = skill.metadata
            results.append((meta, skill_dir, label))
    return results


# ---------------------------------------------------------------------------
# Registry builder (called by engine)
# ---------------------------------------------------------------------------


def build_registry(
    sources: list[dict],
    enabled_names: list[str],
    notice: Callable[[str], None] | None = None,
) -> SkillRegistry:
    """Build a ``SkillRegistry`` containing only the enabled skills.

    Discovers all skills from sources, then registers only those whose
    name appears in *enabled_names*.  Returns the registry (may be empty).
    Every skill Settings lists can be enabled, so each is loaded the way it
    was discovered; one roomkit refuses even so is told to *notice*.
    """
    from roomkit.skills import SkillRegistry

    registry = SkillRegistry()
    enabled_set = set(enabled_names)
    for meta, skill_path, _label in discover_all_skills(sources):
        if meta.name not in enabled_set:
            continue
        try:
            _register(registry, skill_path)
        except Exception as exc:
            logger.exception("Failed to register skill %s from %s", meta.name, skill_path)
            if notice is not None:
                notice(f"The skill \u201c{meta.name}\u201d was not loaded: {exc}")
    return registry


def _register(registry: SkillRegistry, skill_path: Path) -> None:
    from roomkit.skills import SkillValidationError

    try:
        registry.register(skill_path)
    except SkillValidationError:
        # Refused for its folder's name, most often: handed over as read.
        skill = _read_lenient(skill_path)
        if skill is None:
            raise
        registry.add(skill)
