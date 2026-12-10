"""A voice model whose session start ends while it loads is closed, not left open."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from roomkit_assistant import model_manager
from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_vc_helpers import warm_up


class Model:
    def __init__(self, error: Exception | None = None) -> None:
        self.loaded = asyncio.Event()
        self.loading = asyncio.Event()
        self.closed = asyncio.Event()
        self.error = error

    async def warmup(self) -> None:
        self.loading.set()
        await self.loaded.wait()
        if self.error is not None:
            raise self.error

    async def close(self) -> None:
        assert self.loaded.is_set(), "closed while its model was still loading"
        self.closed.set()


async def test_a_cancelled_start_ends_at_once_and_closes_the_model_once_loaded():
    model = Model()
    start = asyncio.create_task(warm_up(model))
    await model.loading.wait()

    start.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(start, 1)
    assert not model.closed.is_set()

    model.loaded.set()
    await asyncio.wait_for(model.closed.wait(), 1)


async def test_a_model_that_fails_to_load_is_closed_and_its_error_raised():
    model = Model(RuntimeError("out of memory"))
    model.loaded.set()

    with pytest.raises(RuntimeError, match="out of memory"):
        await warm_up(model)

    await asyncio.wait_for(model.closed.wait(), 1)


async def test_a_loaded_model_stays_open():
    model = Model()
    model.loaded.set()
    await warm_up(model)
    await asyncio.sleep(0)
    assert not model.closed.is_set()


async def test_another_speech_model_replaces_the_cached_one_closed(qapp, monkeypatch):
    built: list[Model] = []

    def provider(_config):
        # Two models at once may not fit in memory: the first goes before.
        assert all(model.closed.is_set() for model in built)
        built.append(Model())
        built[-1].loaded.set()
        return built[-1]

    monkeypatch.setattr("roomkit.voice.stt.SherpaOnnxSTTProvider", provider)
    monkeypatch.setattr(
        model_manager, "build_stt_config", lambda *_args, **_kwargs: SimpleNamespace()
    )
    engine = Engine()
    first = await engine._build_local_stt({"vc_stt_model": "a"}, "", "cpu")
    assert await engine._build_local_stt({"vc_stt_model": "a"}, "", "cpu") is first
    second = await engine._build_local_stt({"vc_stt_model": "b"}, "", "cpu")

    assert first.closed.is_set() and not second.closed.is_set()
