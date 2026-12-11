"""Stable settings page identities shared by navigation and the page stack."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from roomkit_assistant.components import components
from roomkit_assistant.widgets.settings.about_page import _AboutPage
from roomkit_assistant.widgets.settings.audio_page import AudioPage
from roomkit_assistant.widgets.settings.conversation_page import ConversationPage
from roomkit_assistant.widgets.settings.diagnostics_page import DiagnosticsPage
from roomkit_assistant.widgets.settings.dictation_page import _DictationPage
from roomkit_assistant.widgets.settings.general_page import _GeneralPage
from roomkit_assistant.widgets.settings.integrations_page import IntegrationsPage
from roomkit_assistant.widgets.settings.library_page import LibraryPage
from roomkit_assistant.widgets.settings.model_library import model_groups
from roomkit_assistant.widgets.settings.privacy_page import PrivacyPage
from roomkit_assistant.widgets.settings.providers_page import (
    PROVIDERS,
    ProvidersPage,
    credential_name,
)
from roomkit_assistant.widgets.settings.search import SearchTarget
from roomkit_assistant.widgets.settings.wakeword_page import _WakeWordPage


@dataclass(frozen=True)
class PageSpec:
    key: str
    title: str
    group: str
    icon: str
    create: Callable[[dict], QWidget]
    refresh: str = ""
    search: tuple[SearchTarget, ...] = ()


PAGE_SPECS = (
    PageSpec(
        "general",
        "General",
        "Workspace",
        "squares-2x2",
        _GeneralPage,
        search=(
            SearchTarget(
                "Appearance & theme", "light dark clair sombre apparence", "theme_picker"
            ),
            SearchTarget(
                "Assistant shortcut",
                "hotkey keyboard raccourci clavier",
                "assistant_hotkey",
                fallback="assistant_hotkey_enabled",
                unavailable="Enable the assistant shortcut to change its keys.",
            ),
            SearchTarget(
                "Enable assistant shortcut", "hotkey activer raccourci", "assistant_hotkey_enabled"
            ),
            SearchTarget(
                "Spoken language",
                "language transcription speech recognition stt detect",
                "spoken_language",
            ),
        ),
    ),
    PageSpec(
        "conversation",
        "Conversation",
        "Workspace",
        "chat-bubble",
        ConversationPage,
        "refresh",
        search=(
            SearchTarget(
                "Conversation mode",
                "AI provider realtime voice channel intelligence",
                "voice.mode_picker",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Text chat model",
                "typed messages text chat written discussion texte écrit llm model modèle",
                "text_chat.llm.provider",
                (("tabs", 1),),
            ),
            SearchTarget(
                "Image generation",
                "images draw drawing picture illustration génération d'images dessin "
                "openai gemini nano banana grok imagine muse",
                "images.provider",
                (("tabs", 2),),
            ),
            SearchTarget(
                "System instructions",
                "system prompt instructions système",
                "prompt",
                (("tabs", 3),),
            ),
            SearchTarget(
                "Default personality",
                "attitudes persona personnalité ton",
                "attitude_combo",
                (("tabs", 3),),
            ),
            SearchTarget(
                "Personality presets",
                "attitudes custom personnalités",
                "attitudes",
                (("tabs", 3),),
            ),
            SearchTarget(
                "Listen · STT",
                "transcription speech recognition reconnaissance vocale",
                "voice.vc_stt_provider",
                (("tabs", 0), ("voice.pipeline_tabs", 0)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure transcription.",
            ),
            SearchTarget(
                "Think · LLM",
                "language model intelligence modèle langage",
                "voice.llm.provider",
                (("tabs", 0), ("voice.pipeline_tabs", 1)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure reasoning.",
            ),
            SearchTarget(
                "Thinking & effort",
                "reasoning effort thinking réflexion raisonnement claude gemini",
                "voice.llm.reasoning",
                (("tabs", 0), ("voice.pipeline_tabs", 1)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode with Claude or Gemini to set "
                "thinking and effort.",
            ),
            SearchTarget(
                "Speak · TTS",
                "speech synthesis voix synthèse",
                "voice.vc_tts_provider",
                (("tabs", 0), ("voice.pipeline_tabs", 2)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure speech synthesis.",
            ),
            SearchTarget(
                "Audio tags",
                "expressive voice whisper laugh sigh tags delivery elevenlabs gemini",
                "voice._cloud.vc_tts_audio_tags",
                (("tabs", 0), ("voice.pipeline_tabs", 2)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to let the assistant direct its voice.",
            ),
            SearchTarget(
                "Agent behavior",
                "turn taking jev thinker speaking decision",
                "voice._agent.speak_policy",
                (("tabs", 0), ("voice.pipeline_tabs", 3)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure agent behavior.",
            ),
            SearchTarget(
                "Assistant role",
                "role rôle jev classifier deciding what it is asked questions owner",
                "voice._agent.agent_role",
                (("tabs", 0), ("voice.pipeline_tabs", 3)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode and a deciding model to set its role.",
            ),
            SearchTarget(
                "Background tasks model",
                "work in the background tasks worker llm model tâches de fond",
                "voice._agent.tasks_llm.provider",
                (("tabs", 0), ("voice.pipeline_tabs", 3)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure background tasks.",
            ),
            SearchTarget(
                "Barge-in",
                "interruption interrompre semantic",
                "voice.vc_interruption_mode",
                (("tabs", 0), ("voice.pipeline_tabs", 0)),
                fallback="voice.mode_picker",
                unavailable="Select Voice Channel mode to configure barge-in here.",
            ),
        ),
    ),
    PageSpec(
        "audio",
        "Audio & voice",
        "Workspace",
        "waveform",
        AudioPage,
        "refresh",
        search=(
            SearchTarget(
                "Microphone",
                "input device entrée micro périphérique",
                "processing.input_combo",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Audio output",
                "speaker output device haut parleur sortie",
                "processing.output_combo",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Lower other apps",
                "duck music volume quieter baisser musique son autres applications",
                "processing.lower_other_apps",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Other apps' level",
                "duck level dB volume niveau autres applications",
                "processing.lower_other_apps_level",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Join a call",
                "call meeting Zoom Meet Teams appel réunion roomkit microphone",
                "processing.join_call",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Transcribe call audio only",
                "STT transcription réunion Voice Channel",
                "processing.call_transcription_only",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Echo cancellation", "AEC écho webrtc speex", "processing.aec", (("tabs", 0),)
            ),
            SearchTarget(
                "Noise reduction",
                "denoise rnnoise gtcrn dpdfnet bruit",
                "processing.denoise",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Voice detection",
                "VAD détection parole silero",
                "processing.vad_model",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Voice detection threshold",
                "VAD threshold seuil sensibilité advanced",
                "processing.vad_threshold",
                (("tabs", 0),),
                "processing.vad_advanced",
                "processing.vad_model",
                "Select a voice detection model to tune its threshold.",
            ),
            SearchTarget(
                "Turn detector",
                "smart turn fin parole",
                "processing.turn_detector",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Inference device",
                "CPU GPU CUDA CoreML",
                "processing.inference_device",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Speaker recognition",
                "speakers identification diarization enrollment locuteurs voix",
                "speakers._enable_cb",
                (("tabs", 1),),
            ),
            SearchTarget(
                "Speaker model",
                "speaker local identification modèle locuteur",
                "speakers._model_combo",
                (("tabs", 1),),
            ),
            SearchTarget(
                "Recognition threshold",
                "speaker sensitivity seuil reconnaissance locuteur",
                "speakers._threshold_slider",
                (("tabs", 1),),
                "speakers.threshold_advanced",
            ),
            SearchTarget(
                "Primary speaker",
                "listen only primary speaker principal locuteur",
                "speakers._primary_cb",
                (("tabs", 1),),
            ),
            SearchTarget(
                "Your name with Meta Muse",
                "muse speaker first voice nom première voix",
                "speakers._muse.user_name",
                (("tabs", 1),),
            ),
        ),
    ),
    PageSpec(
        "dictation",
        "Dictation",
        "Workspace",
        "microphone",
        _DictationPage,
        "refresh_model_combo",
        search=(
            SearchTarget("Enable dictation", "dictée activer activation", "enabled"),
            SearchTarget("Dictation provider", "dictée transcription STT local", "stt_provider"),
            SearchTarget(
                "Dictation shortcut",
                "dictée hotkey raccourci clavier",
                "hotkey",
                fallback="enabled",
                unavailable="Enable dictation to change its shortcut.",
            ),
            SearchTarget(
                "Dictation local model",
                "dictée modèle téléchargé whisper parakeet",
                "_model_combo",
                fallback="stt_provider",
                unavailable="Select Local to choose a dictation model.",
            ),
            SearchTarget("Dictation language", "dictée langue français english", "language"),
            SearchTarget(
                "Translate dictation to English",
                "dictée traduction anglais whisper",
                "translate",
                fallback="stt_provider",
                unavailable="Translation requires Local dictation with a Whisper model.",
            ),
        ),
    ),
    PageSpec(
        "wakeword",
        "Wake Word",
        "Workspace",
        "bolt",
        _WakeWordPage,
        "refresh",
        search=(
            SearchTarget("Wake phrases", "mot réveil éveil phrase activation", "_phrases"),
            SearchTarget(
                "Wake word model", "mot réveil éveil kroko modèle fichiers prérequis", "_model_row"
            ),
            SearchTarget(
                "Listen for the wake word",
                "mot réveil éveil activer écouter hands-free",
                "_enabled",
                fallback="_phrases",
                unavailable="Type a phrase and download its model to listen for it.",
            ),
            SearchTarget("Wake word sensitivity", "mot réveil sensibilité phrase", "_sensitivity"),
            SearchTarget(
                "Automatic hangup", "idle session timeout raccrocher silence", "_hangup_enabled"
            ),
            SearchTarget(
                "Quiet period",
                "idle timeout délai silence raccrocher",
                "_hangup_seconds",
                fallback="_hangup_enabled",
                unavailable="Enable automatic hangup to change its delay.",
            ),
        ),
    ),
    PageSpec(
        "providers",
        "Providers & keys",
        "Capabilities",
        "plug",
        ProvidersPage,
        "refresh",
        search=tuple(
            SearchTarget(
                f"{name} {credential_name(key)}",
                f"{uses} clé clef jeton token credentials secret fournisseur",
                f"fields.{key}",
            )
            for key, name, uses in PROVIDERS
        ),
    ),
    PageSpec(
        "models",
        "Models & components",
        "Capabilities",
        "layers",
        LibraryPage,
        "refresh",
        search=(
            SearchTarget(
                "Download local models",
                "AI Models modèles télécharger whisper pocket vui VAD TTS STT smart turn",
                "models.search",
                (("tabs", 0),),
            ),
            SearchTarget(
                "Local LLMs (llama.cpp)",
                "GGUF Hugging Face llama.cpp LLM modèles locaux télécharger recommended "
                "recommandés search recherche quantization quant RAM mémoire memory",
                "llms.search",
                (("tabs", 1),),
            ),
            SearchTarget(
                "Install components",
                "backends extras installer composants dependencies dépendances",
                "components.search",
                (("tabs", 2),),
            ),
            *(
                SearchTarget(
                    model.name,
                    f"local model modèles télécharger {group.title} {model.detail}",
                    f"models.rows.{model.id}",
                    (("tabs", 0),),
                )
                for group in model_groups()
                for model in group.models
            ),
            *(
                SearchTarget(
                    f"{component.title} component",
                    f"install backend extra composant {component.description}",
                    f"components.rows.{component.extra}",
                    (("tabs", 2),),
                )
                for component in components()
            ),
        ),
    ),
    PageSpec(
        "integrations",
        "Integrations",
        "Capabilities",
        "sparkles",
        IntegrationsPage,
        "refresh",
        search=(
            SearchTarget(
                "Installed skills",
                "compétences activation instructions activer skills",
                "skills._my_skills_tab.search",
                (("tabs", 2),),
                fallback="skills._my_skills_tab.empty.button",
            ),
            SearchTarget(
                "Online skills · skills.sh",
                "compétences skills marketplace recherche installer en ligne",
                "skills._marketplace_tab._search_input",
                (("tabs", 2),),
            ),
            SearchTarget(
                "Skill sources",
                "sources compétences repository dépôt git local folder dossier",
                "skills.sources.search",
                (("tabs", 2),),
                fallback="skills.sources.empty.button",
            ),
            SearchTarget(
                "MCP servers",
                "serveurs outils integrations OAuth autorisation skills compétences publiées "
                "instructions consignes headers en-têtes authorization bearer token basic api key",
                "mcp.catalog.search",
                (("tabs", 0),),
                fallback="mcp.catalog.empty.button",
            ),
            SearchTarget(
                "ACP agents",
                "agents projets code roomkit-code Claude Code Codex install adapter adaptateur",
                "acp.catalog.search",
                (("tabs", 4),),
                fallback="acp.catalog.empty.button",
            ),
            SearchTarget(
                "CLI tools",
                "command line outils commandes integrations environment variables",
                "cli.catalog.search",
                (("tabs", 1),),
                fallback="cli.catalog.empty.button",
            ),
            SearchTarget(
                "Tools",
                "outils intégrés activer désactiver built-in tools enable disable bureau "
                "desktop clipboard presse-papiers screen écran timers minuteries",
                "tools.first_toggle",
                (("tabs", 3),),
            ),
            SearchTarget(
                "File folders",
                "fichiers dossiers files folders read lire pdf downloads téléchargements "
                "documents bureau desktop",
                "tools.add_folder",
                (("tabs", 3),),
            ),
            SearchTarget(
                "Web search",
                "web recherche internet search fetch page exa openai",
                "tools.search_provider",
                (("tabs", 3),),
            ),
            SearchTarget(
                "Tool search",
                "find_tools threshold tool count tokens context window catalogue",
                "tool_search.mode",
            ),
        ),
    ),
    PageSpec(
        "privacy",
        "Privacy & memory",
        "System",
        "user-group",
        PrivacyPage,
        search=(
            SearchTarget(
                "Conversation memory",
                "history conversations mémoire historique confidentialité",
                "conversation_memory",
            ),
            SearchTarget(
                "Session recording",
                "record audio enregistrement wav confidentialité",
                "recording_enabled",
            ),
            SearchTarget(
                "Recording folder",
                "output dossier destination enregistrement wav",
                "output_dir",
                fallback="recording_enabled",
                unavailable="Enable session recording to edit its output folder.",
            ),
        ),
    ),
    PageSpec(
        "diagnostics",
        "Diagnostics",
        "System",
        "waveform",
        DiagnosticsPage,
        "refresh",
        search=(
            SearchTarget(
                "Recorded audio",
                "recordings fichiers enregistrements WAV audio debug",
                "recordings.search",
                tabs=(("tabs", 0),),
            ),
            SearchTarget(
                "Pipeline capture",
                "diagnostics debug taps capture audio débogage stages",
                "capture.stages",
                tabs=(("tabs", 1),),
            ),
            SearchTarget(
                "Capture folder",
                "debug dossier output WAV",
                "capture.directory",
                tabs=(("tabs", 1),),
            ),
            SearchTarget(
                "Telemetry & tracing",
                "diagnostics traces métriques observabilité",
                "telemetry.provider",
                tabs=(("tabs", 2),),
            ),
            SearchTarget(
                "Collector endpoint",
                "OTLP OpenTelemetry export protocol service",
                "telemetry.otlp_endpoint",
                tabs=(("tabs", 2),),
                fallback="telemetry.provider",
                unavailable="Choose OpenTelemetry to configure the collector connection.",
            ),
            SearchTarget(
                "Include error messages",
                "telemetry traces errors sensitive personal data addresses",
                "telemetry.sensitive_data",
                tabs=(("tabs", 2),),
                fallback="telemetry.provider",
                unavailable="Choose where traces go to set what they record.",
            ),
        ),
    ),
    PageSpec(
        "about",
        "About",
        "System",
        "information-circle",
        _AboutPage,
        search=(
            SearchTarget("About roomkit assistant", "credits à propos version", "copy_info"),
            SearchTarget(
                "Check for updates automatically",
                "update upgrade new version mise à jour nouvelle version",
                "update_check",
            ),
            SearchTarget(
                "MIT license", "licence copyright", "license.button", disclosure="license"
            ),
            SearchTarget(
                "Licenses of the local models",
                "licence attribution commercial use",
                "model_licenses.button",
                disclosure="model_licenses",
            ),
            SearchTarget(
                "Third-party licenses", "licence notices open source libraries qt", "third_party"
            ),
        ),
    ),
)
