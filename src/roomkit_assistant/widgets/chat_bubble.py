"""One chat entry — a subtle bubble for the user, typeset text for the AI."""

from __future__ import annotations

import re
import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from roomkit_assistant import audio_cues
from roomkit_assistant.icons import svg_icon
from roomkit_assistant.images import ImageAttachment, restore_images
from roomkit_assistant.theme import CHAT_FONT_SIZE_PX, colors, fixed_font_family
from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.image_attachments import ImagePreview
from roomkit_assistant.widgets.reply_text import ReplyText

# The links a click opens, in the system's browser or mail application: a
# reply's text is the model's, so no other scheme (file:, an app's own) runs.
_OPENED_SCHEMES = frozenset({"http", "https", "mailto"})


def open_link(url: str) -> bool:
    """Open *url* where the system opens it, when it is a web or mail address."""
    link = QUrl(url)
    if not link.isValid() or link.scheme().lower() not in _OPENED_SCHEMES:
        return False
    return QDesktopServices.openUrl(link)


def _markdown_to_html(text: str, c: dict[str, str], *, spoken: bool = False) -> str:
    """Convert Markdown to the inline-styled HTML used by the chat.

    Qt renders a subset of HTML. Inline styles keep code, links and tables
    legible in both themes.
    """
    from markdown_it import MarkdownIt

    # No raw HTML: "<ctrl>" or "List<T>" is text the model wrote, and QLabel
    # would drop it as an unknown tag.  An address written bare is a link too.
    md = MarkdownIt("commonmark", {"html": False, "linkify": True}).enable(["table", "linkify"])
    # Voice cues ([laughs], <whisper>) show as stage directions, never as
    # Markdown: each goes through as a placeholder, put back after the styles.
    marked, cues = audio_cues.mark(text)
    tokens = md.parse(marked)
    if spoken:
        for token in tokens:
            if token.type in ("heading_open", "heading_close"):
                token.tag = "p"
    body = md.renderer.render(tokens, md.options, {})

    code_bg = c["CODE_BG"]
    accent = c["ACCENT_BLUE"]
    mono = f"font-family:'{fixed_font_family()}'"

    # Style the tags emitted by the Markdown renderer.
    replacements = {
        "<pre>": f'<pre style="background:{code_bg}; padding:8px 10px;'
        f' {mono}; font-size:12px; white-space:pre-wrap;">',
        "<code>": f'<code style="background:{code_bg}; {mono}; font-size:12px; padding:1px 4px;">',
        "<table>": '<table style="border-collapse:collapse; margin:4px 0;" cellpadding="4">',
        "<th>": '<th style="border-bottom:1px solid; padding:4px 8px; text-align:left;">',
        "<td>": '<td style="padding:4px 8px;">',
        "<a ": f'<a style="color:{accent};" ',
    }
    for old, new in replacements.items():
        body = body.replace(old, new)

    # Strip background from <code> inside <pre> (already has bg)
    body = re.sub(
        r"(<pre[^>]*>)\s*<code[^>]*>",
        rf'\1<code style="{mono}; font-size:12px;">',
        body,
    )
    if cues:
        muted = c.get("TEXT_SECONDARY") or c["BUBBLE_AI_TEXT"]
        body = audio_cues.unmark(body, cues, muted)

    text_color = c["BUBBLE_AI_TEXT"]
    # Match the live-reveal typography (the label's own family, the shared
    # size) so finalization doesn't visibly reflow the text.
    return f'<div style="color:{text_color}; font-size:{CHAT_FONT_SIZE_PX}px;">{body}</div>'


# Assistant word-reveal pacing.  ~230 ms/word ≈ 260 WPM — deliberately a
# bit faster than speech (~150 WPM) so the text never lags far behind the
# voice, while still *rolling out* rather than appearing at once.  When the
# unrevealed backlog grows (a provider that delivers the transcript in big
# chunks, e.g. Grok), the reveal accelerates to catch up.
_STREAM_WORD_MS = 230
_STREAM_CATCHUP_MS = 80
_STREAM_BACKLOG_WORDS = 12

# How fast a voice goes through text, to tell what a cut reply had said
# when it was cut: ~16 characters a second (ElevenLabs in French, measured
# on whole replies).  roomkit reports how long the reply played, not the
# words: an estimate is all there is, and a word or two off is fine here.
_SPOKEN_MS_PER_CHAR = 60


def _said_in(text: str, heard_ms: int) -> str:
    """The words of *text* a voice had said after *heard_ms*, ending on a
    whole word, with "…" when the text goes on.  The first word at least:
    it showed at once, and an entry of "…" alone says nothing."""
    heard_chars = heard_ms // _SPOKEN_MS_PER_CHAR
    if heard_chars >= len(text):
        return text
    words: list[str] = []
    end = 0
    for word in text.split():
        end = text.index(word, end) + len(word)
        if end > heard_chars and words:
            break
        words.append(word)
    return _trail_off(" ".join(words))


# A voice cue ("[short pause]", "<break time=\"1s\"/>") reveals as one word,
# never as a half that shows its marks.
_REVEAL_WORD_RE = re.compile(r"\[[^\]\n]{1,40}\]\S*|<[^<>\n]{1,50}>\S*|\S+")


def _reveal_words(text: str) -> list[str]:
    return _REVEAL_WORD_RE.findall(text)


def _trail_off(said: str) -> str:
    said = said.rstrip(",;:—–- ")
    return said if said.endswith((".", "!", "?", "…")) else said + "…"


class _SpeakerLabel(QLabel):
    """The speaker's name above a bubble; a plain click on it once it is nameable."""

    clicked = Signal()

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self._clickable = False

    def set_clickable(self, clickable: bool) -> None:
        self._clickable = clickable
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        self.setToolTip("Click to say who this is" if clickable else "")

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 — Qt override
        if self._clickable and event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class _InterruptedMark(QWidget):
    """The light mark under a reply the user cut or spoke over: a raised
    hand and one word, in the muted colour, under the reply's first letter."""

    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        # The hand's stroke under the reply's first letter: the row margin
        # (16), the text padding (14), its label's inset, less the icon's own.
        layout.setContentsMargins(36, 0, 16, 2)
        layout.setSpacing(4)
        self._icon = QLabel()
        self._icon.setFixedSize(13, 13)
        self._text = QLabel("Interrupted")
        layout.addWidget(self._icon)
        layout.addWidget(self._text)
        layout.addStretch()
        self.setToolTip("This reply was interrupted")
        themed_style(
            self._text,
            lambda c: (
                f"QLabel {{ color: {c['TEXT_SECONDARY']}; font-size: 11px;"
                f" background: transparent; }}"
            ),
        )
        bind_theme(self, self._render_icon)

    def show_overlap(self) -> None:
        self._text.setText("Speech overlapped")
        self.setToolTip("Both voices were transcribed at the same time")
        self.show()

    def _render_icon(self) -> None:
        color = colors()["TEXT_SECONDARY"]
        self._icon.setPixmap(svg_icon("hand-raised", color, 13).pixmap(13, 13))


class ChatBubble(QFrame):
    """One chat entry: user/other in a right-hugging grey bubble with a
    timestamp; assistant as a bubble-less, full-column serif paragraph."""

    streaming_tick = Signal()
    speaker_clicked = Signal()

    def __init__(
        self,
        text: str,
        role: str = "assistant",
        parent=None,
        speaker_name: str = "",
        images: tuple[ImageAttachment, ...] = (),
        *,
        spoken: bool = False,
    ) -> None:
        super().__init__(parent)
        self._role = role
        self._spoken = spoken
        self._overlap = False
        self._speaker_name = speaker_name
        # The voice the turn came from, when the STT tells voices apart
        # ("Speaker B"): the chat relabels it once it has a name.
        self.voice = ""
        self._finalized = False
        self.setToolTip(datetime.now().strftime("%H:%M"))
        self._raw_text = text
        self._images = images

        # Word-by-word streaming state
        self._stream_words: list[str] = []
        self._stream_index = 0
        # When the first words showed: the voice started about then.
        self._stream_started: float | None = None
        self._stream_timer = QTimer(self)
        self._stream_timer.timeout.connect(self._stream_tick)
        self._streaming_connected = False
        # finalize() arrived while words were still revealing — complete
        # the animation first, then do the real finalization.
        self._finalize_pending = False

        is_user = role in ("user", "other")

        # ── Container ──
        # User/other messages keep a subtle bubble; assistant text renders
        # bubble-less, as a full-column typeset paragraph (the modern
        # AI-chat look).  A fixed-width paragraph also keeps the word
        # reveal calm: only the height grows, line by line — the old
        # width-hugging bubble reflowed in both axes on every tick.
        self._bubble = QFrame()
        self._bubble.setObjectName("bubbleFrame")
        if is_user:
            bubble_color = "BUBBLE_OTHER_BG" if role == "other" else "BUBBLE_USER_BG"
            themed_style(
                self._bubble,
                lambda c: (
                    f"QFrame#bubbleFrame {{"
                    f"  background-color: {c[bubble_color]};"
                    f"  border-radius: 18px;"
                    f"  border-top-right-radius: 6px;"
                    f"}}"
                ),
            )
        else:
            self._bubble.setStyleSheet("QFrame#bubbleFrame { background: transparent; }")

        # ── Message text ──
        self._label: QLabel | ReplyText
        if is_user:
            self._label = QLabel(text)
            self._label.setWordWrap(True)
            self._label.setTextFormat(Qt.PlainText)
        else:
            self._label = ReplyText(text)
            self._label.anchorClicked.connect(lambda url: open_link(url.toString()))
        # One conversation typeface for both speakers — the window's own
        # (theme.py), at a shared size; the roles differ only in *framing*
        # (the user's bubble vs the assistant's open column).
        if is_user:
            self._bubble.setMaximumWidth(304)
            themed_style(
                self._label,
                lambda c: (
                    f"QLabel {{"
                    f"  color: {(c['BUBBLE_USER_TEXT'] if is_user else c['BUBBLE_AI_TEXT'])};"
                    f"  font-size: {CHAT_FONT_SIZE_PX}px;"
                    f"  line-height: 1.5;"
                    f"  padding: 11px 14px 11px 14px;"
                    f"  background: transparent;"
                    f"}}"
                ),
            )
        else:
            # Keep the wrap measure fixed as a reply streams in.
            themed_style(
                self._label,
                lambda c: (
                    f"QTextBrowser#assistantReply {{"
                    f"  border: 0; padding: 0;"
                    f"  color: {c['BUBBLE_AI_TEXT']};"
                    f"  font-size: {CHAT_FONT_SIZE_PX}px;"
                    f"  background: transparent;"
                    f"}}"
                ),
            )

        bubble_layout = QVBoxLayout(self._bubble)
        bubble_layout.setContentsMargins(0, 0, 0, 0)
        bubble_layout.setSpacing(0)
        self._image_layout = QVBoxLayout()
        self._image_layout.setContentsMargins(8, 8, 8, 0)
        self._image_layout.setSpacing(6)
        bubble_layout.addLayout(self._image_layout)
        self._render_images()
        bubble_layout.addWidget(self._label)
        self._label.setVisible(bool(text) or not images)
        if not is_user:
            # Cap the measure on the container; the trailing row stretch
            # below pins it left when the window is wider than the measure.
            self._bubble.setMaximumWidth(680)

        # ── Row: user bubble hugs the right; assistant text owns the row ──
        # Giving the assistant container the full row width (stretch 1, no
        # trailing spacer) is what keeps the word reveal steady: the text
        # wraps inside a fixed measure instead of resizing its own box.
        row = QHBoxLayout()
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(0)
        if is_user:
            row.addStretch()
            row.addWidget(self._bubble)
        else:
            row.addWidget(self._bubble, 1)
            row.addStretch()

        # ── Interruption mark ── (assistant only; shown when cut or talked over)
        self._interrupted_label: _InterruptedMark | None = None
        if not is_user:
            self._interrupted_label = _InterruptedMark()
            self._interrupted_label.setVisible(False)

        # ── Outer layout ──
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 3, 0, 1)
        outer.setSpacing(0)

        # ── Speaker name label (shown above bubble for identified speakers) ──
        self._speaker_label: _SpeakerLabel | None = None
        if is_user:
            self._speaker_label = _SpeakerLabel(speaker_name or "")
            self._speaker_label.clicked.connect(self.speaker_clicked)
            spk_align = Qt.AlignRight if role == "user" else Qt.AlignLeft
            self._speaker_label.setAlignment(spk_align)
            themed_style(
                self._speaker_label,
                lambda c: (
                    f"QLabel {{"
                    f"  color: {c['SPEAKER_LABEL']};"
                    f"  font-size: 10px;"
                    f"  font-weight: 500;"
                    f"  background: transparent;"
                    f"  padding: 0px 14px 1px 14px;"
                    f"}}"
                ),
            )
            self._speaker_label.setVisible(bool(speaker_name))
            outer.addWidget(self._speaker_label)

        outer.addLayout(row)
        if self._interrupted_label is not None:
            outer.addWidget(self._interrupted_label)
        self.setStyleSheet("background: transparent;")
        bind_theme(self, self._refresh_markdown)

    @property
    def role(self) -> str:
        return self._role

    @property
    def finalized(self) -> bool:
        return self._finalized

    def snapshot(self) -> dict:
        entry = {
            "kind": "message",
            "role": self._role,
            "text": self._raw_text,
            "speaker": self._speaker_name,
            "time": self.toolTip(),
            "interrupted": not self._overlap
            and self._interrupted_label is not None
            and not self._interrupted_label.isHidden(),
        }
        if self._spoken:
            entry["spoken"] = True
        if self._overlap:
            entry["overlap"] = True
        if self._images:
            entry["images"] = [image.snapshot() for image in self._images]
        return entry

    def _render_images(self) -> None:
        while self._image_layout.count():
            item = self._image_layout.takeAt(0)
            if item is not None and (widget := item.widget()) is not None:
                widget.deleteLater()
        for image in self._images:
            self._image_layout.addWidget(ImagePreview(image, size=240))
        self._image_layout.setContentsMargins(
            8 if self._images else 0,
            8 if self._images else 0,
            8 if self._images else 0,
            8 if self._images and not self._raw_text else 0,
        )

    def restore(self, entry: dict) -> None:
        """History is shown immediately, without replaying a speaking animation."""
        self._stream_timer.stop()
        self._images = restore_images(entry.get("images", []))
        self._render_images()
        self._label.setVisible(bool(self._raw_text) or not self._images)
        self._complete_finalize()
        self.setToolTip(entry.get("time", ""))
        if self._interrupted_label is not None:
            if entry.get("overlap"):
                self._overlap = True
                self._interrupted_label.show_overlap()
            else:
                self._interrupted_label.setVisible(bool(entry.get("interrupted")))

    def set_speaker_name(self, name: str) -> None:
        self._speaker_name = name
        if self._speaker_label is not None:
            self._speaker_label.setText(name)
            self._speaker_label.setVisible(bool(name))

    def set_speaker_clickable(self, clickable: bool) -> None:
        if self._speaker_label is not None:
            self._speaker_label.set_clickable(clickable)

    def set_text(self, text: str) -> None:
        self._raw_text = text
        self._label.setText(text)

    def append_text(self, text: str) -> None:
        self._raw_text += text
        self._label.setText(self._raw_text)

    def text(self) -> str:
        return self._raw_text

    def start_streaming(self, full_text: str) -> None:
        """Begin the word-by-word reveal for an assistant bubble.

        The reveal is paced (see the module constants) so the text *rolls
        out* roughly alongside the voice instead of appearing at once, and
        ``update_stream`` extends the target text without resetting the
        words already shown.
        """
        self._stream_timer.stop()
        if not self._streaming_connected:
            self._stream_timer.timeout.connect(self.streaming_tick.emit)
            self._streaming_connected = True
        self._stream_words = []
        self._stream_index = 0
        self._stream_started = time.monotonic()
        self.update_stream(full_text)

    def update_stream(self, full_text: str) -> None:
        """Update the reveal target with a newer (fuller) transcript.

        Providers deliver the transcript on their own cadence — Gemini in a
        trickle, Grok in a few large chunks — so the target text may jump
        while the reveal keeps its own pace; a growing backlog accelerates
        the timer instead of snapping the text into place.
        """
        self._raw_text = full_text
        display = (
            re.sub(r"(?m)^ {0,3}#{1,6}(?:[ \t]+|$)", "", full_text) if self._spoken else full_text
        )
        self._stream_words = _reveal_words(display)
        if not self._stream_words:
            self._label.setText(display)
            return
        if self._stream_index == 0:
            # First words show immediately — the bubble must not sit empty.
            self._stream_index = 1
            self._show_revealed()
        if self._stream_index < len(self._stream_words) and not self._stream_timer.isActive():
            self._stream_timer.setInterval(_STREAM_WORD_MS)
            self._stream_timer.start()

    def _show_revealed(self) -> None:
        """The words revealed so far; their voice cues as stage directions."""
        shown = " ".join(self._stream_words[: self._stream_index])
        if any(audio_cues.cues(shown)):
            self._label.setTextFormat(Qt.RichText)
            self._label.setText(audio_cues.to_html(shown, colors()["TEXT_SECONDARY"]))
        else:
            self._label.setTextFormat(Qt.PlainText)
            self._label.setText(shown)

    def _stream_tick(self) -> None:
        """Reveal the next word; complete a pending finalization at the end."""
        if self._stream_index >= len(self._stream_words):
            self._stream_timer.stop()
            if self._finalize_pending:
                self._complete_finalize()
            return
        self._stream_index += 1
        self._show_revealed()
        backlog = len(self._stream_words) - self._stream_index
        self._stream_timer.setInterval(
            _STREAM_CATCHUP_MS if backlog > _STREAM_BACKLOG_WORDS else _STREAM_WORD_MS
        )

    def finalize(self, *, interrupted: bool = False) -> None:
        """Freeze the bubble — after the reveal finishes, if one is running.

        A provider that sends its full transcript before the audio ends
        (Grok, OpenAI) finalizes almost immediately; snapping the complete
        text into place here is what killed the rolling-text feel.  The
        animation is left to finish and the real finalization (markdown
        render, timestamp) happens on its last tick.

        *interrupted* is the exception: the voice already stopped, so a
        reveal still pacing itself would be theater — the text lands at
        once, marked as cut short (cut_short() first trims it to what was
        said).
        """
        if interrupted:
            if self._interrupted_label is not None:
                self._interrupted_label.setVisible(True)
            self._complete_finalize()
            return
        if self._role not in ("user", "other") and self._stream_index < len(self._stream_words):
            self._finalize_pending = True
            if not self._stream_timer.isActive():
                self._stream_timer.start()
            return
        self._complete_finalize()

    def cut_short(self, heard_ms: int = -1) -> None:
        """The voice was cut: keep only what it had said, marked as cut short.

        *heard_ms* is how much of the reply played.  At -1 (not measured)
        the time since its first words showed stands for it: the words
        revealed do not, since a reveal catching up on a provider's text
        (Gemini writes ahead of its voice) runs past the voice.
        """
        if heard_ms < 0 and self._stream_started is not None:
            heard_ms = int((time.monotonic() - self._stream_started) * 1000)
        if heard_ms >= 0:
            self._raw_text = _said_in(self._raw_text, heard_ms)
        self.finalize(interrupted=True)

    def talked_over(self) -> None:
        """The user spoke over this reply and a full-duplex voice took it from
        there: its entry ends with the mark.  Nothing was cut, so its words
        keep revealing at their pace."""
        if self._interrupted_label is not None:
            self._overlap = True
            self._interrupted_label.show_overlap()
        self.finalize()

    def _refresh_markdown(self) -> None:
        if self._finalized and self._role not in ("user", "other"):
            self._label.setText(_markdown_to_html(self._raw_text, colors(), spoken=self._spoken))

    def _complete_finalize(self) -> None:
        self._finalize_pending = False
        self._stream_timer.stop()
        if self._streaming_connected:
            self._stream_timer.timeout.disconnect(self.streaming_tick.emit)
            self._streaming_connected = False
        self._finalized = True
        # Update timestamp to finalization time
        self.setToolTip(datetime.now().strftime("%H:%M"))

        # Render markdown for assistant bubbles only
        if self._role not in ("user", "other"):
            try:
                c = colors()
                html = _markdown_to_html(self._raw_text, c, spoken=self._spoken)
                self._label.setTextFormat(Qt.RichText)
                self._label.setText(html)
                self._label.setTextInteractionFlags(
                    Qt.TextSelectableByMouse
                    | Qt.LinksAccessibleByMouse
                    | Qt.LinksAccessibleByKeyboard
                )
            except Exception:
                pass  # keep plain text on failure
