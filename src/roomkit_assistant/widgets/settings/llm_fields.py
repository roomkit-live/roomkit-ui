"""The rows that choose an LLM, the same in every place one is chosen.

Think · LLM (the conversation), the Agent tab's background tasks and the Text
chat tab each pick a provider, its model, its reasoning (Claude's thinking and
effort, Gemini's thinking level) and a local server's or a GGUF's own fields,
with one component, :class:`LLMFields`, so no place offers what another does
not. Each saves under its role's keys (``providers.LLM_ROLES``): Think · LLM's
``vc_*``, the tasks' ``vc_background_*``, typed messages' ``text_*``; a role
other than the conversation also offers Think · LLM's model, and an empty field
of its own takes Think · LLM's (``providers.llm_settings``), save its reasoning,
where empty means the model's default.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from shiboken6 import isValid

from roomkit_assistant import gguf_models as hub
from roomkit_assistant.features import AI_PROVIDER_FEATURES
from roomkit_assistant.providers import LLM_PROVIDERS, LLM_ROLES
from roomkit_assistant.providers.llamacpp import DEFAULT_CONTEXT
from roomkit_assistant.widgets.settings.controls import FeedbackLabel, SettingsForm
from roomkit_assistant.widgets.settings.feature_hints import offer_install, populate_provider_combo
from roomkit_assistant.widgets.settings.model_combos import (
    choice_combo,
    populate_editable_models,
    select_model,
)


def _catalog(provider: str) -> list[Any]:
    """roomkit's offline chat catalog of a cloud *provider*: its class's
    ``available_models()``, data that needs no vendor SDK nor key.  Raises when
    the class cannot be imported."""
    if provider == "anthropic":
        from roomkit.providers.anthropic import AnthropicAIProvider

        return AnthropicAIProvider.available_models()
    if provider == "openai":
        from roomkit.providers.openai import OpenAIAIProvider

        return OpenAIAIProvider.available_models()
    from roomkit.providers.gemini import GeminiAIProvider

    return GeminiAIProvider.available_models()


# A voice-channel turn always declares tools (the built-ins at least) and
# roomkit's OpenAI provider speaks Chat Completions: it refuses every turn on
# a model its catalog tags Responses-only, and every turn with tools on one
# tagged chat_tools_refused.  Listing them would offer a model that never
# answers.
_OPENAI_REFUSED_TAGS = frozenset({"responses_only", "chat_tools_refused"})


def _catalog_models(
    provider: str, *, refused_tags: frozenset[str] = frozenset()
) -> list[tuple[str, str]]:
    """``(display name, model id)`` for the current models of a roomkit chat catalog.

    The catalogs are pure data (``list[ModelInfo]``), no vendor SDK.
    Deprecated models are left out — a saved one is still kept, see
    ``select_model``.  A dated snapshot and its dateless alias share a name;
    the first listed stands for both.  Empty if the catalog cannot be read.
    """
    try:
        models = _catalog(provider)
    except Exception:
        return []
    seen: set[str] = set()
    options: list[tuple[str, str]] = []
    for model in models:
        if model.deprecated or refused_tags & set(model.capabilities):
            continue
        label = model.display_name or model.id
        if label not in seen:
            seen.add(label)
            options.append((label, model.id))
    return options


def _deprecated_label(provider: str, model_id: str) -> str | None:
    """``"<name> (deprecated)"`` when the catalog flags *model_id*, else None."""
    try:
        models = _catalog(provider)
    except Exception:
        return None
    for model in models:
        if model.id == model_id and model.deprecated:
            return f"{model.display_name or model.id} (deprecated)"
    return None


def _catalog_tags(provider: str, model_id: str) -> set[str]:
    """The capability tags a roomkit catalog gives *model_id*; empty if unknown."""
    try:
        models = _catalog(provider)
    except Exception:
        return set()
    for model in models:
        if model.id == model_id:
            return set(model.capabilities)
    return set()


# Values: engine_vc_helpers.CLAUDE_THINKING / CLAUDE_EFFORTS / GEMINI_THINKING_LEVELS.
CLAUDE_THINKING_OPTIONS = [("Model default", ""), ("On", "on"), ("Off (answers sooner)", "off")]
CLAUDE_EFFORT_OPTIONS = [
    ("Model default", ""),
    ("Low (fastest)", "low"),
    ("Medium", "medium"),
    ("High", "high"),
    ("Extra high", "xhigh"),
    ("Max (slowest)", "max"),
]
GEMINI_THINKING_OPTIONS = [
    ("Model default", ""),
    ("Off (fastest)", "none"),
    ("Minimal", "minimal"),
    ("Low", "low"),
    ("Medium", "medium"),
    ("High", "high"),
]

_CLAUDE_REASONING_HINT = (
    "Thinking and a higher effort make Claude slower to answer. With thinking off, "
    "the effort still sets how much it says and how readily it uses tools."
)
_GEMINI_REASONING_HINT = "A lower level makes Gemini answer sooner."

# What roomkit sends a Claude its catalog tags so (RFC §6.7, roomkit 0.98).
_CLAUDE_CAVEATS = (
    ("effort_refused", "This model takes no effort setting."),
    ("reasoning_floor_low", "This model always thinks: Off runs it at low effort."),
    ("thinking_off_between_tools", "Off still lets it think between tool calls."),
    ("thinking_off_effort_high", "With thinking off, Extra high and Max run as High."),
)


def claude_reasoning_note(model_id: str) -> str:
    """The Claude hint, with what this model does differently (roomkit's catalog)."""
    tags = _catalog_tags("anthropic", model_id)
    caveats = [caveat for tag, caveat in _CLAUDE_CAVEATS if tag in tags]
    return " ".join([_CLAUDE_REASONING_HINT, *caveats])


def gemini_reasoning_note(model_id: str) -> str:
    """The Gemini hint, with what this model does differently (roomkit's catalog)."""
    tags = _catalog_tags("gemini", model_id)
    if not tags:
        return _GEMINI_REASONING_HINT
    if "thinking_level" not in tags:
        caveat = "This model takes no level: only Off changes how it thinks."
    elif "thinking_required" in tags:
        caveat = "This model always thinks: Off runs it at its lowest level."
    elif "thinking_level_minimal" not in tags:
        caveat = "Minimal runs as Low on this model."
    else:
        return _GEMINI_REASONING_HINT
    return f"{_GEMINI_REASONING_HINT} {caveat}"


VC_ANTHROPIC_MODELS = _catalog_models("anthropic") or [("Claude Sonnet 5.5", "claude-sonnet-5-5")]
VC_OPENAI_MODELS = _catalog_models("openai", refused_tags=_OPENAI_REFUSED_TAGS)
VC_GEMINI_MODELS = _catalog_models("gemini")


# A cloud provider's model before the user picks one: its factory's default
# (Claude's is the catalog's first).
_DEFAULT_MODELS = {"openai": "gpt-6-luna", "gemini": "gemini-3.8-flash"}


def cloud_model_combo(provider: str, model_id: str) -> QComboBox:
    """Think · LLM's model dropdown for a cloud *provider*, on *model_id*:
    Claude's lineup from its catalog; OpenAI's and Gemini's editable, any id
    their API takes."""
    combo = QComboBox()
    if provider == "anthropic":
        for label, catalog_id in VC_ANTHROPIC_MODELS:
            combo.addItem(label, catalog_id)
        select_model(combo, model_id, _deprecated_label("anthropic", model_id))
        return combo
    combo.setEditable(True)
    lineup = VC_OPENAI_MODELS if provider == "openai" else VC_GEMINI_MODELS
    populate_editable_models(combo, lineup, model_id or _DEFAULT_MODELS[provider])
    return combo


def cloud_model(combo: QComboBox) -> str:
    """The model id a ``cloud_model_combo`` is on."""
    if combo.isEditable():
        return combo.currentText().strip()
    return combo.currentData() or VC_ANTHROPIC_MODELS[0][1]


# What a local model's thinking switch does, by role and by provider.
CONVERSATION_THINKING_HINTS = {
    "local": (
        "Off, a reasoning model (Qwen3, DeepSeek-R1) answers at once instead of thinking "
        "for seconds before a word is spoken. A model that always reasons (Qwen3 "
        "Thinking-2507) then says its reasoning aloud: turn this on for it."
    ),
    "llamacpp": (
        "Off, a reasoning model (Qwen3, Qwen3.5) answers at once. On, it thinks before "
        "each reply, and seconds may pass before a word is spoken. Its thinking is never "
        "read aloud."
    ),
}

_DEFAULT_LOCAL_URL = "http://localhost:11434/v1"
_LOCAL_MODEL_EXAMPLE = "e.g. qwen2.5:7b"
_DEFAULT_CONTEXT = str(DEFAULT_CONTEXT)
_LLAMACPP_NOTE = (
    "Nothing to install: the first session downloads llama.cpp, and the model unless "
    "it is already here (Models & components → LLMs, which shows each download's "
    "progress); the server then stays up between sessions."
)


@cache
def _machine() -> hub.Machine:
    return hub.machine()


def gguf_status(model: str, context: int) -> tuple[str, str]:
    """Whether *model* (``repo:quant`` or a ``.gguf`` path) is here, and
    whether it fits this computer for *context* tokens: a warning, never a
    refusal."""
    if model.endswith(".gguf"):
        path = Path(model).expanduser()
        if not path.is_file():
            return "No file at this path.", "error"
        size, params = path.stat().st_size, 0
        prefix = hub.gb(size)
    else:
        found = hub.cached(model)
        known = hub.recommended(model)
        if found is not None:
            size, params = found.size, known.params if known else 0
            prefix = f"Downloaded · {hub.gb(size)}"
        elif known is not None:
            size, params = known.size, known.params
            prefix = f"Not downloaded yet ({hub.gb(size)})"
        else:
            return (
                "Not downloaded: the first session downloads it, without showing its "
                "progress. Download it in Models & components → LLMs to follow it.",
                "neutral",
            )
    here = _machine()
    verdict = hub.fit(size, params, context, here)
    text, _tone = hub.FIT_LABELS[verdict]
    if verdict == hub.TOO_BIG:
        need = hub.gb(hub.memory_needed(size, params, context))
        return (
            f"{prefix} · {text}: it needs about {need}, about {hub.gb(here.budget)} is "
            "available. It may not load, or run slowly.",
            "error",
        )
    return f"{prefix} · {text}", "success" if verdict == hub.FITS else "neutral"


class GGUFCombo(QComboBox):
    """The GGUF field: the models downloaded into the Hugging Face cache to
    pick from, or any ``repo:quant`` or ``.gguf`` path typed in."""

    refilled = Signal()

    def __init__(self, current: str, placeholder: str) -> None:
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        edit = self.lineEdit()
        assert edit is not None  # editable
        self._edit: QLineEdit = edit
        edit.setPlaceholderText(placeholder)
        self.setAccessibleName("GGUF model")
        self._fill(current)
        from roomkit_assistant.widgets.settings.model_jobs import model_downloads

        self._runner = model_downloads()
        self._runner.changed.connect(self._download_changed)

    def _fill(self, current: str) -> None:
        self.blockSignals(True)
        self.clear()
        for model in hub.cached_models():
            self.addItem(model.reference, model.reference)
            self.setItemData(
                self.count() - 1, f"{model.name} · {hub.gb(model.size)}", Qt.ToolTipRole
            )
        self.setCurrentIndex(self.findText(current) if current else -1)
        self.setEditText(current)
        self.blockSignals(False)
        self.refilled.emit()

    def text(self) -> str:
        return self.currentText().strip()

    def setText(self, text: str) -> None:  # noqa: N802 — the QLineEdit it replaced
        self.setEditText(text)

    def placeholderText(self) -> str:  # noqa: N802
        return self._edit.placeholderText()

    @Slot(str)
    def _download_changed(self, key: str) -> None:
        # A GGUF download finished, or one was deleted.
        if key.startswith("gguf:") and key not in self._runner.states:
            self._fill(self.text())


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("settingsHint")
    return label


class LLMFields:
    """The rows of *role*'s LLM, added to a form by :meth:`add_rows`.

    *same_label* names a first choice that takes Think · LLM's model (a role
    other than the conversation). *thinking* is a local model's thinking until
    the user sets it, *thinking_hints* what it does (by provider: "local",
    "llamacpp"); *tool_use* offers a local server's tool-use switch.
    """

    def __init__(
        self,
        settings: dict,
        role: str,
        *,
        parent: QWidget,
        same_label: str | None = None,
        thinking: bool = False,
        thinking_hints: dict[str, str],
        tool_use: bool = True,
    ) -> None:
        self._settings = settings
        self._provider_key, self._prefix = LLM_ROLES[role]
        self._inherits = same_label is not None
        self._thinking = thinking
        self._thinking_hints = thinking_hints
        self._tool_use = tool_use
        self._parent = parent
        self.entries: list[tuple[str, str]] = [
            *([(same_label, "")] if same_label is not None else []),
            *LLM_PROVIDERS,
        ]
        self.provider = QComboBox()
        populate_provider_combo(self.provider, self.entries, AI_PROVIDER_FEATURES)
        values = [value for _label, value in self.entries]
        saved = settings.get(self._provider_key, "" if self._inherits else "anthropic")
        self.provider.setCurrentIndex(values.index(saved) if saved in values else 0)
        # provider → its widgets, and its field name → how to read it
        self._rows: dict[str, list[QWidget]] = {}
        self._readers: dict[str, dict[str, Callable[[], Any]]] = {}
        # field name → what it read before the user touched it
        self._shown: dict[str, Any] = {}
        # field name ("anthropic_model", "llamacpp_thinking" …) → its input
        self.fields: dict[str, QWidget] = {}
        self.reasoning = QWidget()
        self._reasoning_note = _hint("")
        self._chatgpt_list: tuple[QComboBox, QLabel] | None = None

    def _own(self, name: str, default: Any = "") -> Any:
        """The role's saved *name* field (``text_local_model``, ``vc_local_model`` …)."""
        return self._settings.get(self._prefix + name, default)

    def _think_llm(self, name: str, default: str = "") -> str:
        """Think · LLM's *name* field, which an empty one of the role's takes."""
        return str(self._settings.get("vc_" + name) or default)

    def _example(self, name: str, default: str, example: str) -> str:
        """A field's placeholder: Think · LLM's value it takes when left
        empty, for a role that takes it; else what it expects."""
        if self._inherits:
            return f"As in Think · LLM: {self._think_llm(name, default)}"
        return example

    def add_rows(self, form: QFormLayout, label: str) -> None:
        form.addRow(label, self.provider)
        form.addRow("", offer_install(self.provider, self.entries, AI_PROVIDER_FEATURES))
        for provider in ("anthropic", "openai", "gemini"):
            self._add_cloud(form, provider)
        self._add_reasoning(form)
        self._add_chatgpt(form)
        self._add_local(form)
        self._add_llamacpp(form)
        for field in (self.provider, *self.fields.values()):
            if isinstance(field, QComboBox | QLineEdit):
                field.setProperty("settingsFormField", True)
        self.provider.currentIndexChanged.connect(lambda _i: self.update_visibility())
        self._shown = {
            name: read() for readers in self._readers.values() for name, read in readers.items()
        }

    def _add_cloud(self, form: QFormLayout, provider: str) -> None:
        name = f"{provider}_model"
        model = self._own(name) or (self._think_llm(name) if self._inherits else "")
        combo = cloud_model_combo(provider, str(model))
        self.fields[name] = combo
        label = QLabel("Model")
        form.addRow(label, combo)
        self._rows[provider] = [label, combo]
        self._readers[provider] = {name: lambda: cloud_model(combo)}

    def _add_chatgpt(self, form: QFormLayout) -> None:
        """The models the signed-in ChatGPT account offers, read from it: no
        fixed lineup, as what an account may run depends on its plan."""
        name = "chatgpt_model"
        model = str(self._own(name) or (self._think_llm(name) if self._inherits else ""))
        combo = QComboBox()
        combo.setEditable(True)
        combo.setCurrentText(model)
        if (line := combo.lineEdit()) is not None:
            line.setPlaceholderText("Sign in with ChatGPT to list its models")
        note = _hint("")
        self.fields[name] = combo
        label = QLabel("Model")
        form.addRow(label, combo)
        form.addRow(note)
        self._rows["chatgpt"] = [label, combo, note]
        self._readers["chatgpt"] = {name: lambda: combo.currentText().strip()}
        self._chatgpt_list = (combo, note)

    def _add_reasoning(self, form: QFormLayout) -> None:
        """Claude's thinking and effort, Gemini's thinking level: one block
        under the model, so search has one place to land. OpenAI has none:
        see ``engine_vc_helpers.reasoning_options``."""
        rows = SettingsForm(self.reasoning)
        thinking = choice_combo(CLAUDE_THINKING_OPTIONS, str(self._own("anthropic_thinking")))
        effort = choice_combo(CLAUDE_EFFORT_OPTIONS, str(self._own("anthropic_effort")))
        level = choice_combo(GEMINI_THINKING_OPTIONS, str(self._own("gemini_thinking")))
        thinking_label, effort_label = QLabel("Thinking"), QLabel("Effort")
        level_label = QLabel("Thinking level")
        rows.addRow(thinking_label, thinking)
        rows.addRow(effort_label, effort)
        rows.addRow(level_label, level)
        rows.addRow(self._reasoning_note)
        form.addRow(self.reasoning)
        self.fields.update(
            anthropic_thinking=thinking, anthropic_effort=effort, gemini_thinking=level
        )
        self._rows["anthropic"] += [thinking_label, thinking, effort_label, effort]
        self._rows["gemini"] += [level_label, level]
        self._readers["anthropic"].update(
            anthropic_thinking=lambda: thinking.currentData() or "",
            anthropic_effort=lambda: effort.currentData() or "",
        )
        self._readers["gemini"]["gemini_thinking"] = lambda: level.currentData() or ""
        anthropic = self.fields["anthropic_model"]
        gemini = self.fields["gemini_model"]
        assert isinstance(anthropic, QComboBox) and isinstance(gemini, QComboBox)
        anthropic.currentIndexChanged.connect(lambda _i: self._update_reasoning_note())
        gemini.currentTextChanged.connect(lambda _t: self._update_reasoning_note())

    def _update_reasoning_note(self) -> None:
        current = self.current()
        effort = self.fields["anthropic_effort"]
        if current == "anthropic":
            model = cloud_model(self.fields["anthropic_model"])  # type: ignore[arg-type]
            self._reasoning_note.setText(claude_reasoning_note(model))
            # Disabled, not reset: the pick returns with a model that takes it.
            takes_effort = "effort_refused" not in _catalog_tags("anthropic", model)
            effort.setEnabled(takes_effort and self.provider.isEnabled())
        elif current == "gemini":
            model = cloud_model(self.fields["gemini_model"])  # type: ignore[arg-type]
            self._reasoning_note.setText(gemini_reasoning_note(model))

    def _add_local(self, form: QFormLayout) -> None:
        url = QLineEdit(str(self._own("local_base_url")))
        url.setPlaceholderText(
            self._example("local_base_url", _DEFAULT_LOCAL_URL, _DEFAULT_LOCAL_URL)
        )
        url_label = QLabel("Base URL")
        form.addRow(url_label, url)
        model = QLineEdit(str(self._own("local_model")))
        model.setPlaceholderText(
            self._example("local_model", _LOCAL_MODEL_EXAMPLE, _LOCAL_MODEL_EXAMPLE)
        )
        model_label = QLabel("Model")
        form.addRow(model_label, model)
        self.fields.update(local_base_url=url, local_model=model)
        rows: list[QWidget] = [url_label, url, model_label, model]
        readers: dict[str, Callable[[], Any]] = {
            "local_base_url": lambda: url.text().strip(),
            "local_model": lambda: model.text().strip(),
        }
        if self._tool_use:
            tools = QCheckBox("Model supports tool use (function calling)")
            tools.setChecked(bool(self._own("local_tools", True)))
            tools_label = QLabel("")
            form.addRow(tools_label, tools)
            self.fields["local_tools"] = tools
            rows += [tools_label, tools]
            readers["local_tools"] = tools.isChecked
        rows += self._add_thinking(form, "local", readers)
        self._rows["local"] = rows
        self._readers["local"] = readers

    def _add_llamacpp(self, form: QFormLayout) -> None:
        from roomkit_assistant.providers.llamacpp import DEFAULT_MODEL

        fallback = self._think_llm("llamacpp_model", DEFAULT_MODEL) or DEFAULT_MODEL
        gguf = GGUFCombo(
            str(self._own("llamacpp_model")),
            f"As in Think · LLM: {_short_model(fallback)}" if self._inherits else DEFAULT_MODEL,
        )
        gguf.setToolTip(
            "A model downloaded in Models & components → LLMs, a Hugging Face GGUF as "
            "repo:quant, or the path of a local .gguf file."
        )
        browse = QPushButton("Browse…")
        browse.setCursor(Qt.PointingHandCursor)
        browse.setAutoDefault(False)
        browse.clicked.connect(lambda: self._browse_gguf(gguf))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(gguf, 1)
        row.addWidget(browse)
        gguf_label = QLabel("GGUF Model")
        form.addRow(gguf_label, row)
        context = QLineEdit(str(self._own("llamacpp_context") or ""))
        context.setPlaceholderText(
            self._example("llamacpp_context", _DEFAULT_CONTEXT, _DEFAULT_CONTEXT)
            + " (tokens; tools count against it)"
        )
        context_label = QLabel("Context")
        form.addRow(context_label, context)
        status = FeedbackLabel()
        form.addRow("", status)
        note = _hint(_LLAMACPP_NOTE)
        form.addRow("", note)

        def show_status() -> None:
            model = gguf.text() or fallback
            fallback_context = self._think_llm("llamacpp_context", _DEFAULT_CONTEXT)
            try:
                tokens = int(context.text().strip() or fallback_context or _DEFAULT_CONTEXT)
            except ValueError:
                tokens = int(_DEFAULT_CONTEXT)
            status.set_status(*gguf_status(model, tokens))

        gguf.editTextChanged.connect(lambda _text: show_status())
        gguf.refilled.connect(show_status)
        context.textChanged.connect(lambda _text: show_status())
        show_status()
        readers: dict[str, Callable[[], Any]] = {
            "llamacpp_model": lambda: gguf.text().strip(),
            "llamacpp_context": lambda: context.text().strip(),
        }
        self.fields.update(llamacpp_model=gguf, llamacpp_context=context)
        thinking = self._add_thinking(form, "llamacpp", readers)
        self._rows["llamacpp"] = [
            gguf_label,
            gguf,
            browse,
            context_label,
            context,
            status,
            note,
            *thinking,
        ]
        self._readers["llamacpp"] = readers

    def _add_thinking(
        self, form: QFormLayout, provider: str, readers: dict[str, Callable[[], Any]]
    ) -> list[QWidget]:
        name = f"{provider}_thinking"
        box = QCheckBox("Model thinking (slower answers)")
        box.setChecked(bool(self._own(name, self._thinking)))
        label = QLabel("")
        form.addRow(label, box)
        hint = _hint(self._thinking_hints.get(provider, ""))
        form.addRow("", hint)
        readers[name] = box.isChecked
        self.fields[name] = box
        return [label, box, hint]

    def _browse_gguf(self, field: GGUFCombo) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self._parent, "Select a GGUF Model", "", "GGUF models (*.gguf)"
        )
        if path:
            field.setText(path)

    def current(self) -> str:
        """The provider chosen; empty for Think · LLM's model."""
        return self.entries[self.provider.currentIndex()][1]

    def update_visibility(self, enabled: bool | None = None) -> None:
        """Show the chosen provider's fields; *enabled* greys them all."""
        if enabled is not None:
            self.provider.setEnabled(enabled)
        on = self.provider.isEnabled()
        current = self.current()
        for provider, widgets in self._rows.items():
            for widget in widgets:
                widget.setVisible(provider == current)
                widget.setEnabled(on)
        self.reasoning.setVisible(current in ("anthropic", "gemini"))
        self._update_reasoning_note()
        if current == "chatgpt":
            self._list_chatgpt_models()

    def _list_chatgpt_models(self) -> None:
        """Ask the account for its models once, when ChatGPT is first shown:
        a request to OpenAI, never made for a provider nobody chose."""
        if self._chatgpt_list is None:
            return
        combo, note = self._chatgpt_list
        self._chatgpt_list = None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no event loop runs (a test building the page)
            return
        loop.create_task(_fill_chatgpt_models(combo, note, self._settings))

    def get_settings(self) -> dict:
        """The provider and its fields; another provider's as saved, save what
        the user changed there before choosing this one (a field may show
        Think · LLM's value without holding one of its own)."""
        current = self.current()
        out: dict[str, Any] = {self._provider_key: current}
        for provider, readers in self._readers.items():
            for name, read in readers.items():
                key = self._prefix + name
                value = read()
                if provider == current or value != self._shown[name]:
                    out[key] = value
                elif key in self._settings:
                    out[key] = self._settings[key]
        return out


async def _fill_chatgpt_models(combo: QComboBox, note: QLabel, settings: dict) -> None:
    """List the account's models in *combo*, keeping what it shows; the first
    when nothing was chosen.  Settings may close before the answer comes."""
    from roomkit_assistant import chatgpt_account
    from roomkit_assistant.features import FeatureUnavailableError

    try:
        account = chatgpt_account.chosen_account(settings)
        if account is None:
            message = "Sign in with ChatGPT in Providers & keys to list its models."
            models = []
        else:
            message = ""
            models = await chatgpt_account.manager().models(account.id)
    except FeatureUnavailableError:
        message, models = "", []
    except Exception as exc:  # the account's service: shown, never raised
        message, models = f"Could not list the account's models: {exc}", []
    if not isValid(combo):
        return
    note.setText(message)
    note.setVisible(bool(message))
    current = combo.currentText().strip()
    populate_editable_models(
        combo, [(m.name, m.id) for m in models], current or (models[0].id if models else "")
    )


def _short_model(model: str) -> str:
    """A GGUF path by its file name; a repo:quant as it is."""
    return Path(model).name if model.endswith(".gguf") else model
