"""Tests for engine_tools pure helpers and the set_attitude lookup."""

import json

import pytest

from roomkit_assistant import settings as settings_module
from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_tools import compose_attitude_prompt


def test_compose_attitude_prompt_appends_section():
    out = compose_attitude_prompt("base prompt", "be cheerful")
    assert out.startswith("base prompt")
    assert "# Attitude" in out
    assert out.endswith("be cheerful")


def test_compose_attitude_prompt_empty_attitude_is_verbatim():
    assert compose_attitude_prompt("base prompt", "") == "base prompt"


def test_compose_attitude_prompt_empty_base():
    assert compose_attitude_prompt("", "") == ""
    assert "# Attitude" in compose_attitude_prompt("", "x")


# -- set_attitude reads the session's settings, not the keyring -------------
# load_settings() reads every secret from the OS keyring, synchronously on the
# event loop (a Keychain prompt on macOS), for one JSON list.


@pytest.fixture
def engine(qapp, monkeypatch):
    def keyring_read():
        raise AssertionError("set_attitude must not reload settings mid-session")

    monkeypatch.setattr(settings_module, "load_settings", keyring_read)
    eng = Engine()
    eng._session_settings = {
        "custom_attitudes": json.dumps([{"name": "Pirate", "text": "Talk like a pirate."}])
    }
    return eng


async def test_a_custom_attitude_comes_from_the_session_settings(engine):
    result = json.loads(await engine._apply_attitude_by_name("pirate"))

    assert result["status"] == "ok"
    assert result["attitude"] == "Pirate"
    assert engine._attitude == "Talk like a pirate."


async def test_an_unknown_attitude_is_refused_listing_the_custom_ones_too(engine):
    from roomkit import ToolRefusedError

    with pytest.raises(ToolRefusedError, match="Unknown attitude 'Grumpy cat'") as refused:
        await engine._apply_attitude_by_name("Grumpy cat")

    assert "Pirate" in refused.value.message


# -- the session prompt, shared by both modes ---------------------------------


def test_the_session_prompt_appends_the_selected_attitude(qapp):
    from roomkit_assistant.engine import Engine

    engine = Engine()
    prompt = engine._compose_session_prompt(
        {
            "system_prompt": "Be brief.",
            "selected_attitude": "Pirate",
            "custom_attitudes": json.dumps([{"name": "Pirate", "text": "Arr."}]),
        }
    )

    assert prompt == "Be brief.\n\n# Attitude\nArr."
    assert engine._base_system_prompt == "Be brief."
    assert engine._attitude_name == "Pirate"


async def test_an_attitude_change_keeps_the_memory_of_past_sessions(engine):
    from types import SimpleNamespace

    engine._compose_session_prompt({"system_prompt": "Be brief."})
    engine._memory_recap = "## Memory of previous conversations"
    prompts = []
    engine._ai_channel = SimpleNamespace(set_system_prompt=prompts.append)

    await engine._apply_attitude_by_name("pirate")
    engine._ai_channel = None

    assert prompts == [
        "Be brief.\n\n## Memory of previous conversations\n\n# Attitude\nTalk like a pirate."
    ]


def test_a_new_session_starts_without_the_last_ones_recap(qapp):
    from roomkit_assistant.engine import Engine

    engine = Engine()
    engine._memory_recap = "## Memory of previous conversations"

    assert engine._compose_session_prompt({"system_prompt": "Be brief."}) == "Be brief."


def test_the_session_prompt_without_an_attitude_is_the_users(qapp):
    from roomkit_assistant.engine import Engine

    engine = Engine()

    assert engine._compose_session_prompt({"system_prompt": "Be brief."}) == "Be brief."


def test_session_info_reports_tools_skills_and_failed_servers(qapp):
    from types import SimpleNamespace

    from roomkit_assistant.engine import Engine

    engine = Engine()
    engine._mcp = SimpleNamespace(
        failed_servers=["broken"], get_tool_server=lambda name: "Clock" if name == "now" else None
    )
    engine._attitude_name = "Pirate"
    skills = SimpleNamespace(
        skill_count=1, all_metadata=lambda: [SimpleNamespace(name="pdf", description="Read PDFs")]
    )
    infos, attitudes = [], []
    engine.session_info.connect(infos.append)
    engine.attitude_changed.connect(attitudes.append)

    engine._emit_session_info(
        provider="gemini",
        model="gemini-2.5",
        mode="realtime",
        models=[
            {
                "role": "Live audio",
                "provider": "gemini",
                "model": "gemini-2.5",
                "description": "Voice · Aoede",
            }
        ],
        tools=[{"name": "now", "description": "Time.\nMore."}],
        skills_registry=skills,
    )
    engine._mcp = None

    assert infos == [
        {
            "provider": "gemini",
            "model": "gemini-2.5",
            "mode": "realtime",
            "models": [
                {
                    "role": "Live audio",
                    "provider": "gemini",
                    "model": "gemini-2.5",
                    "description": "Voice · Aoede",
                }
            ],
            "tools": [{"name": "now", "description": "Time.", "group": "Clock"}],
            "skills": [{"name": "pdf", "description": "Read PDFs"}],
            "failed_servers": ["broken"],
        }
    ]
    assert attitudes == ["Pirate"]
