"""Settings pages outlived by their own background work.

The Settings dialog is destroyed when it closes, while a skills.sh search,
an install or a git clone it started may still be running.  Whatever such
a task does on completion must not reach into the destroyed widgets.
"""

from __future__ import annotations

import asyncio

import pytest
import shiboken6

import roomkit_assistant.skill_git as skill_git
import roomkit_assistant.skill_manager as skill_manager
import roomkit_assistant.skill_well_known as skill_well_known
import roomkit_assistant.widgets.settings.skills.marketplace as marketplace_mod
from roomkit_assistant.settings import _DEFAULTS
from roomkit_assistant.skills_sh_client import SkillsShSkill
from roomkit_assistant.widgets.settings.recordings_page import _HAS_MULTIMEDIA, RecordingsPage
from roomkit_assistant.widgets.settings.skills import _SkillsPage
from roomkit_assistant.widgets.settings.skills.marketplace import MarketplaceTab
from roomkit_assistant.widgets.settings.speakers_page import _SpeakersPage

SKILL = SkillsShSkill(
    id="acme/skills/pdf", skill_id="pdf", name="PDF", source="acme/skills", installs=3
)


async def test_a_search_answered_after_the_dialog_closed_is_dropped(qapp, monkeypatch):
    tab = MarketplaceTab()

    async def search(_client, _query, *, limit=50):
        shiboken6.delete(tab)  # Settings closed while the request was in flight
        return [SKILL]

    monkeypatch.setattr(marketplace_mod.SkillsShClient, "search", search)

    await tab._run_search("pdf", tab._search_seq)  # must not raise on the destroyed widgets


async def test_an_install_finishing_after_the_dialog_closed_is_dropped(qapp):
    async def install(_skill):
        shiboken6.delete(tab)  # Settings closed while the clone ran

    tab = MarketplaceTab(on_install_source=install)
    tab._render([SKILL])

    await tab._do_install(SKILL)  # must not raise on the destroyed widgets


async def test_a_clone_finishing_after_the_dialog_closed_is_dropped(qapp, monkeypatch, tmp_path):
    page = _SkillsPage(dict(_DEFAULTS))

    async def clone_repo(_url):
        shiboken6.delete(page)  # Settings closed while git ran

    monkeypatch.setattr(skill_git, "clone_repo", clone_repo)
    monkeypatch.setattr(skill_manager, "get_repos_dir", lambda: tmp_path)

    await page._run_git_op("https://github.com/acme/skills")  # must not raise


async def test_a_voice_test_finishing_after_the_dialog_closed_is_dropped(qapp, monkeypatch):
    import roomkit_assistant.enrollment as enrollment
    import roomkit_assistant.speaker_manager as speaker_manager

    page = _SpeakersPage(dict(_DEFAULTS))
    page._get_model_path = lambda: "speaker.onnx"
    monkeypatch.setattr(
        speaker_manager,
        "load_speakers",
        lambda: [speaker_manager.SpeakerProfile(name="Ann", embeddings=[[1.0, 0.0]])],
    )

    async def record_and_extract(*_args, **_kwargs):
        shiboken6.delete(page)  # Settings closed during the 3 s recording
        return [1.0, 0.0]

    monkeypatch.setattr(enrollment, "record_and_extract", record_and_extract)

    page._on_test()
    started = asyncio.all_tasks() - {asyncio.current_task()}
    await asyncio.gather(*started)  # must not raise on the destroyed widgets


@pytest.mark.skipif(not _HAS_MULTIMEDIA, reason="PySide6 QtMultimedia not installed")
def test_the_audio_player_goes_away_with_the_page(qapp):
    page = RecordingsPage(dict(_DEFAULTS))
    player, output = page._player, page._audio_output

    shiboken6.delete(page)

    assert not shiboken6.isValid(player)
    assert not shiboken6.isValid(output)


async def test_a_well_known_skill_installed_after_the_dialog_closed_is_still_registered(
    qapp, monkeypatch, tmp_path
):
    # Settings saves its skill sources when it closes; an install finishing
    # later used to leave the skill on disk with no source pointing at it.
    import json

    from roomkit_assistant.settings import load_setting
    from roomkit_assistant.skills_sh_client import SkillsShClient

    skill = SkillsShSkill(id="docs.example/pdf", skill_id="pdf", name="PDF", source="docs.example")
    page = _SkillsPage(dict(_DEFAULTS))
    dest = tmp_path / "well-known" / "docs.example--pdf"

    async def with_install_url(_client, s):
        return s

    async def install(_url, *, skill_name, source):
        shiboken6.delete(page)  # Settings closed during the download
        return dest

    monkeypatch.setattr(SkillsShClient, "with_install_url", with_install_url)
    monkeypatch.setattr(skill_well_known, "install_well_known_skill", install)
    skill = SkillsShSkill(**{**skill.__dict__, "install_url": "https://docs.example/skill.md"})

    await page._install_well_known_marketplace_source(skill)

    sources = json.loads(load_setting("skill_sources"))
    assert [s["path"] for s in sources] == [str(dest)]
