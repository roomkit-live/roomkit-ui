"""The listener over RoomKit's: when it listens, when it stands down, what it hands over."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from roomkit.voice import WakeWordDetection, WakeWordDetector
from roomkit.voice.capture import MockCaptureSource

from roomkit_assistant.wakeword.listener import WakeWordListener

_PHRASE = 7  # blocks filled with this byte are the wake phrase


class FakeDetector(WakeWordDetector):
    name = "fake"

    def __init__(self) -> None:
        self.heard = 0
        self.raises = False

    def process(self, frame, stream):
        self.heard += 1
        if self.raises:
            raise RuntimeError("recognizer exploded")
        if frame.data[0] == _PHRASE:
            return WakeWordDetection(phrase="salut marcel", elapsed_ms=20, confidence=0.9)
        return None

    def reset(self, stream) -> None:
        pass


class World:
    def __init__(self) -> None:
        self.source = MockCaptureSource(sample_rate=16000)
        self.detector = FakeDetector()
        self.loads: list[threading.Thread] = []
        self.marks: list = []
        self.errors: list[str] = []
        self.listener = WakeWordListener(self.source, self.load)
        self.listener.detected.connect(self.marks.append)
        self.listener.error.connect(self.errors.append)

    def load(self) -> FakeDetector:
        self.loads.append(threading.current_thread())
        return self.detector

    @property
    def attached(self) -> bool:
        return bool(self.source._subscribers)

    async def listen(self) -> None:
        self.listener.set_enabled(True)
        await until(lambda: self.attached)


async def until(condition) -> None:
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    assert condition(), "the listener did not get there"


@pytest.fixture
async def world(qapp):
    world = World()
    yield world
    world.listener.close()
    await asyncio.sleep(0)


async def test_it_hears_nothing_until_enabled(world):
    world.listener.resume("settings")
    await asyncio.sleep(0.05)
    assert not world.listener.listening
    assert not world.attached
    assert not world.loads


async def test_the_model_loads_once_off_the_qt_thread(world):
    await world.listen()
    world.listener.suspend("dictation")
    await until(lambda: not world.attached)
    world.listener.resume("dictation")
    await until(lambda: world.attached)
    assert len(world.loads) == 1
    assert world.loads[0] is not threading.main_thread()


async def test_standing_down_while_the_model_loads_does_not_load_it_twice(world):
    gate = threading.Event()
    load = world.load
    world.listener._load_detector = lambda: gate.wait(5) and load()
    world.listener.set_enabled(True)
    await asyncio.sleep(0.02)
    world.listener.suspend("settings")
    world.listener.resume("settings")
    gate.set()
    await until(lambda: world.attached)
    assert len(world.loads) == 1


async def test_the_phrase_hands_over_a_mark_that_replays_it_and_what_follows(world):
    await world.listen()
    world.source.feed_blocks(1, fill=1)
    phrase = world.source.feed_blocks(1, fill=_PHRASE)
    await until(lambda: world.marks)
    request = world.source.feed_blocks(2, fill=3)
    replayed: list[bytes] = []
    world.source.subscribe(lambda frame: replayed.append(frame.data), since=world.marks[0])
    assert replayed[-3:] == phrase + request


async def test_it_stands_down_by_itself_once_the_phrase_is_heard(world):
    await world.listen()
    world.source.feed_blocks(1, fill=_PHRASE)
    await until(lambda: world.marks)
    assert not world.listener.listening
    assert not world.attached  # or it would hear the assistant
    world.listener.resume("session")
    await until(lambda: world.attached)
    world.source.feed_blocks(1, fill=_PHRASE)
    await until(lambda: len(world.marks) == 2)


async def test_other_speech_keeps_it_listening(world):
    await world.listen()
    world.source.feed_blocks(5, fill=1)
    await until(lambda: world.detector.heard == 5)
    assert world.listener.listening
    assert not world.marks


async def test_it_listens_again_only_when_no_reason_to_stand_down_remains(world):
    await world.listen()
    world.listener.suspend("session")
    world.listener.suspend("dictation")
    world.listener.resume("session")
    assert not world.listener.listening
    world.listener.resume("dictation")
    assert world.listener.listening


async def test_a_phrase_heard_as_it_stands_down_opens_nothing(world):
    await world.listen()
    world.source.feed_blocks(1, fill=_PHRASE)
    time.sleep(0.1)  # recognized on its thread while the loop is busy here
    assert world.detector.heard == 1
    world.listener.suspend("settings")
    await asyncio.sleep(0.05)
    assert not world.marks


async def test_a_failure_is_reported_and_the_next_arming_tries_again(world):
    world.detector.raises = True
    await world.listen()
    world.source.feed_blocks(1, fill=1)
    await until(lambda: world.errors)
    assert "recognizer exploded" in world.errors[0]
    assert not world.listener.listening
    world.detector.raises = False
    world.listener.resume("session")
    await until(lambda: world.attached)


async def test_a_model_that_fails_to_load_is_reported_and_loaded_again(world):
    load = world.listener._load_detector

    def broken():
        raise OSError("model file is damaged")

    world.listener._load_detector = broken
    world.listener.set_enabled(True)
    await until(lambda: world.errors)
    assert "model file is damaged" in world.errors[0]
    world.listener._load_detector = load
    world.listener.resume("session")
    await until(lambda: world.attached)


async def test_closing_lets_go_of_the_microphone(world):
    await world.listen()
    world.listener.close()
    await until(lambda: not world.attached)
