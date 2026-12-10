"""Decoding an image leaves the other threads running: a session's microphone among them."""

import os
import threading
import time

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from roomkit_assistant.images import ImageAttachment, decoded_image


def _png(width: int, height: int) -> bytes:
    noise = os.urandom(width * height * 4)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    QImage(noise, width, height, width * 4, QImage.Format_RGB32).save(buffer, "PNG")
    return bytes(buffer.data().data())


def test_other_threads_run_while_an_image_is_decoded(qapp):
    png = _png(2400, 2400)
    ticks: list[float] = []
    done = threading.Event()

    def microphone() -> None:
        while not done.wait(0.001):
            ticks.append(time.perf_counter())

    thread = threading.Thread(target=microphone)
    thread.start()
    try:
        started = time.perf_counter()
        image = decoded_image(png)
        ended = time.perf_counter()
    finally:
        done.set()
        thread.join()

    assert (image.width(), image.height()) == (2400, 2400)
    during = [tick for tick in ticks if started < tick < ended]
    assert len(during) >= 3, f"{len(during)} ticks in {(ended - started) * 1000:.0f} ms"


def test_bytes_that_are_no_image_give_a_null_one(qapp):
    assert decoded_image(b"not an image").isNull()
    assert decoded_image(b"").isNull()


def test_an_attachment_reads_back_as_it_was_taken_in(qapp):
    image = decoded_image(_png(40, 30))
    kept = ImageAttachment.from_image(image, "x").image()
    assert (kept.width(), kept.height()) == (40, 30)
