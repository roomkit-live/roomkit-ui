"""The web tools: the search on the chosen service, the page reader."""

import pytest

from roomkit_assistant import web_tools
from roomkit_assistant.web_tools import SearchUnavailableError, WebTools

BOTH = frozenset(web_tools.WEB_TOOL_NAMES)


def test_exa_needs_no_account():
    tools, missing = WebTools.create({}, BOTH)

    assert missing == ""
    assert tools is not None
    assert [d["name"] for d in tools.definitions] == ["web_search", "web_fetch"]


def test_openai_without_a_key_leaves_the_page_reader_and_says_why():
    tools, missing = WebTools.create({"web_search_provider": "openai"}, BOTH)

    assert "OpenAI key" in missing
    assert tools is not None
    assert [d["name"] for d in tools.definitions] == ["web_fetch"]


def test_openai_searches_on_the_conversation_model_by_default():
    settings = {
        "web_search_provider": "openai",
        "openai_api_key": "sk-test",
        "vc_openai_model": "gpt-test",
    }

    assert web_tools.search_model(settings) == "gpt-test"
    assert web_tools.search_model({**settings, "web_search_openai_model": "gpt-web"}) == "gpt-web"
    tools, missing = WebTools.create(settings, BOTH)
    assert missing == "" and tools is not None and tools.serves("web_search")


def test_openai_without_a_model_is_refused():
    with pytest.raises(SearchUnavailableError, match="model"):
        web_tools.search_backend({"web_search_provider": "openai", "openai_api_key": "sk"})


def test_only_the_wanted_tools_are_built():
    tools, missing = WebTools.create({}, frozenset({"web_fetch"}))
    assert tools is not None and [d["name"] for d in tools.definitions] == ["web_fetch"]

    assert WebTools.create({}, frozenset()) == (None, "")
