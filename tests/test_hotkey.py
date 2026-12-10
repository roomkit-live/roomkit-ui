"""Hotkey matching: a lone modifier tap fires, a chord through it does not."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from roomkit_assistant.hotkey import (
    HotkeyListener,
    _KeyMatcher,
    _modifier_tap_handler,
    _ModifierTap,
)


@pytest.fixture
def keys():
    """pynput's key types — only importable where it finds a display backend."""
    keyboard = pytest.importorskip(
        "pynput.keyboard", reason="pynput needs a display backend", exc_type=ImportError
    )
    return SimpleNamespace(Key=keyboard.Key, char=keyboard.KeyCode.from_char)


# -- the tap itself ----------------------------------------------------------


def test_a_lone_tap_fires():
    tap = _ModifierTap()
    tap.press(True)
    assert tap.release(True)


def test_a_key_pressed_while_held_cancels_the_tap():
    tap = _ModifierTap()
    tap.press(True)
    tap.press(False)
    assert not tap.release(True)


def test_auto_repeat_does_not_reset_a_chord():
    tap = _ModifierTap()
    tap.press(True)
    tap.press(False)
    tap.press(True)  # the modifier repeats while held
    assert not tap.release(True)


def test_the_next_tap_after_a_chord_fires_again():
    tap = _ModifierTap()
    tap.press(True)
    tap.press(False)
    tap.release(True)
    tap.press(True)
    assert tap.release(True)


def test_a_key_pressed_before_the_modifier_does_not_cancel():
    tap = _ModifierTap()
    tap.press(False)
    tap.release(False)
    tap.press(True)
    assert tap.release(True)


# -- pynput matcher ----------------------------------------------------------


def _matcher(hotkey: str) -> tuple[_KeyMatcher, list[int]]:
    fired: list[int] = []
    return _KeyMatcher(hotkey, lambda: fired.append(1)), fired


def test_single_modifier_fires_on_a_lone_tap(keys):
    matcher, fired = _matcher("<ctrl>")
    matcher.press(keys.Key.ctrl_r)
    matcher.release(keys.Key.ctrl_r)
    assert fired == [1]


def test_single_modifier_ignores_a_chord(keys):
    """Before: Ctrl+C toggled dictation when the hotkey was <ctrl>."""
    matcher, fired = _matcher("<ctrl>")
    matcher.press(keys.Key.ctrl)
    matcher.press(keys.char("c"))
    matcher.release(keys.char("c"))
    matcher.release(keys.Key.ctrl)
    assert fired == []


def test_combo_still_fires(keys):
    matcher, fired = _matcher("<ctrl>+<shift>+h")
    for key in (keys.Key.ctrl, keys.Key.shift, keys.char("h")):
        matcher.press(key)
    assert fired == [1]


class FakePynputListener:
    created: list[FakePynputListener] = []

    def __init__(self, on_press, on_release) -> None:
        self.on_press, self.on_release = on_press, on_release
        self.stopped = False
        self.created.append(self)

    def canonical(self, key):
        return key

    def start(self) -> None: ...

    def is_alive(self) -> bool:
        return not self.stopped

    def stop(self) -> None:
        self.stopped = True

    def join(self, timeout: float) -> None: ...


@pytest.fixture
def reloaded(keys, qapp, monkeypatch):
    """A running listener, and a reload with other settings."""
    import pynput.keyboard

    from roomkit_assistant import hotkey as module

    FakePynputListener.created = []
    monkeypatch.setattr(pynput.keyboard, "Listener", FakePynputListener)
    monkeypatch.setattr(module, "_hotkeys_available", lambda: True)
    listener = HotkeyListener(hotkey="<ctrl>+<shift>+h")

    def reload(hotkey: str, enabled: bool = True) -> None:
        saved = {"stt_enabled": enabled, "stt_hotkey": hotkey}
        monkeypatch.setattr("roomkit_assistant.settings.load_setting", saved.__getitem__)
        listener.reload()

    listener.start()
    yield listener, reload
    listener.stop()


def _typed(qapp, listener: HotkeyListener, *pressed) -> int:
    """How many times the shortcut fires when these keys go down, then up."""
    fired: list[int] = []
    listener.hotkey_pressed.connect(lambda: fired.append(1))
    tap = FakePynputListener.created[-1]
    for key in pressed:
        tap.on_press(key)
    for key in pressed:
        tap.on_release(key)
    qapp.processEvents()
    listener.hotkey_pressed.disconnect()
    return len(fired)


def test_macos_keeps_its_one_listener_through_off_and_on(keys, qapp, reloaded, monkeypatch):
    # Creating a second CGEventTap crashes the process (SIGTRAP); switching
    # the shortcut off then on again did.
    monkeypatch.setattr("sys.platform", "darwin")
    listener, reload = reloaded
    old = (keys.Key.ctrl, keys.Key.shift, keys.char("h"))
    new = (keys.Key.ctrl, keys.char("j"))
    assert _typed(qapp, listener, *old) == 1

    reload("<ctrl>+<shift>+h", enabled=False)
    assert not listener.active
    assert _typed(qapp, listener, *old) == 0

    reload("<ctrl>+j")
    assert listener.active
    assert _typed(qapp, listener, *old) == 0
    assert _typed(qapp, listener, *new) == 1
    assert len(FakePynputListener.created) == 1 and not FakePynputListener.created[0].stopped


def test_a_listener_macos_refused_is_tried_again(keys, qapp, reloaded, monkeypatch):
    # Without Accessibility its thread ends at once, with no event tap made.
    monkeypatch.setattr("sys.platform", "darwin")
    listener, reload = reloaded
    FakePynputListener.created[0].stopped = True

    reload("<ctrl>+j")

    assert len(FakePynputListener.created) == 2
    assert _typed(qapp, listener, keys.Key.ctrl, keys.char("j")) == 1


def test_elsewhere_the_listener_ends_with_the_shortcut(keys, qapp, reloaded, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    listener, reload = reloaded

    reload("<ctrl>+<shift>+h", enabled=False)
    assert FakePynputListener.created[0].stopped

    reload("<ctrl>+j")
    assert _typed(qapp, listener, keys.Key.ctrl, keys.char("j")) == 1


def test_an_unparsable_new_shortcut_leaves_none_active(keys, reloaded, monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    listener, reload = reloaded
    messages: list[str] = []
    listener.hotkey_invalid.connect(messages.append)

    reload("<foo>")

    assert not listener.active and "<foo>" in messages[0]


@pytest.mark.parametrize("hotkey", ["", "<foo>", "<ctrl>+<ctrl>", "<ctrl>+"])
def test_an_unparsable_hotkey_is_invalid_not_an_exception(keys, hotkey):
    """Before: HotKey.parse raised and start() took the app down at launch."""
    assert not _KeyMatcher(hotkey).valid


def test_listener_reports_an_unparsable_hotkey(keys, qapp, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    listener = HotkeyListener(hotkey="<foo>")
    messages: list[str] = []
    listener.hotkey_invalid.connect(messages.append)

    listener.start()

    assert messages and "<foo>" in messages[0]
    assert listener._listener is None


# -- macOS NSEvent handler ---------------------------------------------------

_FLAGS_CHANGED, _KEY_DOWN = 12, 10
_CMD_MASK = 1 << 20
_CMD_R, _SHIFT_L = 0x36, 0x38


class FakeEvent:
    def __init__(self, kind: int, keycode: int, flags: int = 0) -> None:
        self._kind, self._keycode, self._flags = kind, keycode, flags

    def type(self) -> int:
        return self._kind

    def keyCode(self) -> int:  # noqa: N802 — NSEvent API
        return self._keycode

    def modifierFlags(self) -> int:  # noqa: N802 — NSEvent API
        return self._flags


def _ns_handler() -> tuple[object, list[int]]:
    fired: list[int] = []
    handler = _modifier_tap_handler({_CMD_R}, _CMD_MASK, _FLAGS_CHANGED, lambda: fired.append(1))
    return handler, fired


def test_nsevent_right_cmd_tap_fires():
    handler, fired = _ns_handler()
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, _CMD_MASK))
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, 0))
    assert fired == [1]


def test_nsevent_right_cmd_c_does_not_fire():
    """Before: with the macOS default <cmd_r>, copying toggled dictation."""
    handler, fired = _ns_handler()
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, _CMD_MASK))
    handler(FakeEvent(_KEY_DOWN, 8))  # C
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, 0))
    assert fired == []


def test_nsevent_another_modifier_while_held_does_not_fire():
    handler, fired = _ns_handler()
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, _CMD_MASK))
    handler(FakeEvent(_FLAGS_CHANGED, _SHIFT_L, _CMD_MASK))
    handler(FakeEvent(_FLAGS_CHANGED, _CMD_R, 0))
    assert fired == []
