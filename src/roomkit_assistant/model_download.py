"""Download infrastructure for local models (raw GitHub, Git LFS, release assets)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from roomkit_assistant.download_flight import single_flight
from roomkit_assistant.model_catalog import (
    _DPDFNET_FILENAME,
    _GTCRN_FILENAME,
    _MODELS_BY_ID,
    _SMART_TURN_FILENAME,
    _SPEAKER_ASSET_SHA256,
    _SPEAKER_ASSET_URLS,
    _SPEAKER_MODELS_BY_ID,
    _VAD_MODELS_BY_ID,
    _VAD_REPO_PATHS,
    DPDFNET_MODEL_ID,
    DPDFNET_SHA256,
    DPDFNET_URL,
    GTCRN_MODEL_ID,
    GTCRN_SHA256,
    GTCRN_URL,
    SMART_TURN_MODEL_ID,
    SMART_TURN_SHA256,
    SMART_TURN_URL,
    WAKEWORD_ARCHIVE,
    ReleaseArchive,
    get_models_dir,
    is_wakeword_model_downloaded,
    model_path,
    speaker_model_path,
    vad_model_path,
    wakeword_model_path,
)

_RAW_URL = "https://raw.githubusercontent.com/anganyAI/edge-ai-models/main"
_LFS_BATCH_URL = "https://github.com/anganyAI/edge-ai-models.git/info/lfs/objects/batch"

# Seconds without a byte (connect, or between reads) before a download fails.
# Without it a stalled connection left the row "downloading" forever.
_TIMEOUT = 30.0

# Progress callback: (bytes_downloaded, total_bytes)
ProgressCallback = Callable[[int, int], None]


def _urlopen(req: urllib.request.Request | str) -> Any:
    return urllib.request.urlopen(req, timeout=_TIMEOUT)  # noqa: S310


def _resolve_lfs_pointer(raw_content: bytes) -> tuple[str, int] | None:
    """Parse a Git LFS pointer and return (oid, size), or None if not LFS."""
    text = raw_content.decode("utf-8", errors="replace")
    if not text.startswith("version https://git-lfs"):
        return None
    oid = ""
    size = 0
    for line in text.splitlines():
        if line.startswith("oid sha256:"):
            oid = line.split(":", 1)[1]
        elif line.startswith("size "):
            size = int(line.split(" ", 1)[1])
    return (oid, size) if oid else None


def _lfs_download_url(oid: str, size: int) -> str:
    """Call the GitHub LFS batch API to get a direct download URL."""
    payload = json.dumps(
        {
            "operation": "download",
            "transfers": ["basic"],
            "objects": [{"oid": oid, "size": size}],
        }
    ).encode()
    req = urllib.request.Request(  # noqa: S310
        _LFS_BATCH_URL,
        data=payload,
        headers={
            "Content-Type": "application/vnd.git-lfs+json",
            "Accept": "application/vnd.git-lfs+json",
        },
    )
    with _urlopen(req) as resp:
        data = json.loads(resp.read())
    obj = data["objects"][0]
    if "error" in obj:
        raise RuntimeError(f"LFS error: {obj['error']}")
    return str(obj["actions"]["download"]["href"])


_CHUNK = 256 * 1024  # 256 KB read chunks


def _download_file(
    url: str,
    target: Path,
    expected_size: int = 0,
    on_bytes: Callable[[int], None] | None = None,
    expected_sha256: str | None = None,
) -> None:
    """Download *url* to *target* atomically, reporting bytes via *on_bytes*.

    Integrity: when *expected_size* is non-zero the byte count must match,
    and when *expected_sha256* is given (the Git LFS OID) the digest must
    match — otherwise the partial file is removed and RuntimeError raised.
    With no expected size, the response's own Content-Length is held to,
    so a connection cut short is not taken for a complete file.
    """
    tmp = target.with_suffix(target.suffix + ".part")
    hasher = hashlib.sha256() if expected_sha256 else None
    received = 0
    try:
        req = urllib.request.Request(url)  # noqa: S310
        with _urlopen(req) as resp, open(tmp, "wb") as fp:
            expected_size = expected_size or _declared_length(resp)
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                fp.write(chunk)
                received += len(chunk)
                if hasher is not None:
                    hasher.update(chunk)
                if on_bytes is not None:
                    on_bytes(len(chunk))
        if expected_size and received != expected_size:
            raise RuntimeError(
                f"size mismatch for {target.name}: expected {expected_size}, got {received}"
            )
        if hasher is not None and hasher.hexdigest() != expected_sha256:
            raise RuntimeError(f"sha256 mismatch for {target.name}: download corrupted")
        # replace, not rename: on Windows rename refuses a file already there (an
        # archive left by a crash), and every retry failed after the download.
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _declared_length(resp: Any) -> int:
    headers = getattr(resp, "headers", None)
    value = str(headers.get("Content-Length", "") if headers is not None else "")
    return int(value) if value.isdigit() else 0


def _progress_sink(progress: ProgressCallback | None, total: int) -> Callable[[int], None]:
    """Report 0 of *total* now, and return an ``on_bytes`` adding up from there."""
    downloaded = 0
    if progress is not None:
        progress(0, total)

    def on_bytes(n: int) -> None:
        nonlocal downloaded
        downloaded += n
        if progress is not None:
            progress(downloaded, total)

    return on_bytes


def _fetch_or_plan(raw_url: str, target: Path) -> tuple[Path, str, int, str] | None:
    """Fetch *raw_url*: a small file is written to *target* now; a Git LFS
    pointer comes back as ``(target, url, size, oid)`` to download later."""
    with _urlopen(raw_url) as resp:
        raw_bytes = resp.read()
    lfs = _resolve_lfs_pointer(raw_bytes)
    if lfs is None:
        _write_whole(target, raw_bytes)
        return None
    oid, size = lfs
    return target, _lfs_download_url(oid, size), size, oid


def _write_whole(target: Path, data: bytes) -> None:
    """Write *target* all or nothing: a file that exists counts as downloaded."""
    tmp = target.with_name(target.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)


def _download_planned(
    planned: list[tuple[Path, str, int, str]], progress: ProgressCallback | None
) -> None:
    """Download the LFS files *_fetch_or_plan* returned, with one progress total."""
    if not planned:
        return
    on_bytes = _progress_sink(progress, sum(size for _, _, size, _ in planned))
    for target, url, size, oid in planned:
        _download_file(url, target, expected_size=size, on_bytes=on_bytes, expected_sha256=oid)


def _download_sized(
    url: str,
    target: Path,
    progress: ProgressCallback | None,
    expected_sha256: str | None = None,
) -> None:
    """Download one file, sized by a HEAD request so progress has a total."""
    req = urllib.request.Request(url, method="HEAD")  # noqa: S310
    with _urlopen(req) as resp:
        total = _declared_length(resp)
    _download_file(
        url,
        target,
        expected_size=total,
        on_bytes=_progress_sink(progress, total),
        expected_sha256=expected_sha256,
    )


@single_flight
def _download_model_sync(
    model_id: str,
    progress: ProgressCallback | None = None,
) -> None:
    """Download all files for *model_id* (blocking).

    *progress(bytes_so_far, total_bytes)* is called periodically.
    Files stored via Git LFS are resolved through the LFS batch API.
    """
    m = _MODELS_BY_ID.get(model_id)
    if m is None:
        raise ValueError(f"Unknown model: {model_id}")

    dest = model_path(model_id)
    if m.archive is not None:
        if not all((dest / name).is_file() for name in m.files):
            _download_archive(m.archive, dest, progress)
        return
    dest.mkdir(parents=True, exist_ok=True)

    # Small files are written as they come; LFS ones are downloaded after,
    # under one progress total.
    planned = []
    for fname in m.files:
        target = dest / fname
        if target.is_file():
            continue  # already downloaded
        lfs = _fetch_or_plan(f"{_RAW_URL}/{model_id}/v1/{fname}", target)
        if lfs is not None:
            planned.append(lfs)
    _download_planned(planned, progress)


@single_flight
def _download_gtcrn_sync(progress: ProgressCallback | None = None) -> None:
    """Download the GTCRN ONNX model (blocking)."""
    dest = get_models_dir() / GTCRN_MODEL_ID
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / _GTCRN_FILENAME
    if target.is_file():
        return
    _download_sized(GTCRN_URL, target, progress, expected_sha256=GTCRN_SHA256)


@single_flight
def _download_dpdfnet_sync(progress: ProgressCallback | None = None) -> None:
    """Download the DPDFNet ONNX model (blocking)."""
    dest = get_models_dir() / DPDFNET_MODEL_ID
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / _DPDFNET_FILENAME
    if target.is_file():
        return
    _download_sized(DPDFNET_URL, target, progress, expected_sha256=DPDFNET_SHA256)


@single_flight
def _download_vad_model_sync(
    model_id: str,
    progress: ProgressCallback | None = None,
) -> None:
    """Download a VAD model (blocking), resolving LFS pointers."""
    m = _VAD_MODELS_BY_ID.get(model_id)
    if m is None:
        raise ValueError(f"Unknown VAD model: {model_id}")

    dest = vad_model_path(model_id)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / m.onnx_file
    if target.is_file():
        return

    lfs = _fetch_or_plan(f"{_RAW_URL}/{_VAD_REPO_PATHS[model_id]}", target)
    if lfs is not None:
        _download_planned([lfs], progress)
    elif progress is not None:
        size = target.stat().st_size
        progress(size, size)


@single_flight
def _download_smart_turn_sync(progress: ProgressCallback | None = None) -> None:
    """Download the smart-turn ONNX model (blocking)."""
    dest = get_models_dir() / SMART_TURN_MODEL_ID
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / _SMART_TURN_FILENAME
    if target.is_file():
        return
    _download_sized(SMART_TURN_URL, target, progress, expected_sha256=SMART_TURN_SHA256)


@single_flight
def _download_wakeword_model_sync(progress: ProgressCallback | None = None) -> None:
    """Download and unpack the wake word model (blocking)."""
    if is_wakeword_model_downloaded():
        return
    _download_archive(WAKEWORD_ARCHIVE, wakeword_model_path(), progress)


def _download_archive(
    archive: ReleaseArchive, dest: Path, progress: ProgressCallback | None
) -> None:
    """Download *archive*, check it, unpack its folder to *dest* (blocking).

    It is held to its published size and sha256 before a byte of it is
    unpacked, and removed once unpacked.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    path = dest.parent / f".{dest.name}.tar.bz2"
    try:
        _download_file(
            archive.url,
            path,
            expected_size=archive.size,
            on_bytes=_progress_sink(progress, archive.size),
            expected_sha256=archive.sha256,
        )
        _unpack_archive(path, dest, archive.folder)
    finally:
        path.unlink(missing_ok=True)


def _unpack_archive(path: Path, dest: Path, folder: str) -> None:
    """Unpack *path*'s top *folder* to *dest*, all or nothing.

    tarfile's "data" filter refuses links, devices and any path leaving the
    staging folder. The folder is unpacked beside *dest* and renamed into
    place, so a cut-off unpack never looks downloaded.
    """
    staging = Path(tempfile.mkdtemp(prefix=".unpack-", dir=dest.parent))
    try:
        with tarfile.open(path, "r:bz2") as tar:
            tar.extractall(staging, filter="data")  # nosec B202 - "data" filter
        unpacked = staging / folder
        if not unpacked.is_dir():
            raise RuntimeError(f"{path.name} holds no {folder} folder")
        if dest.exists():
            shutil.rmtree(dest)
        unpacked.rename(dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


@single_flight
def _download_speaker_model_sync(
    model_id: str,
    progress: ProgressCallback | None = None,
) -> None:
    """Download a speaker embedding model (blocking)."""
    m = _SPEAKER_MODELS_BY_ID.get(model_id)
    if m is None:
        raise ValueError(f"Unknown speaker model: {model_id}")

    dest = speaker_model_path(model_id)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / m.onnx_file
    if target.is_file():
        return

    asset_url = _SPEAKER_ASSET_URLS.get(model_id)
    if asset_url is None:
        raise ValueError(f"No download URL for speaker model: {model_id}")

    _download_sized(asset_url, target, progress, expected_sha256=_SPEAKER_ASSET_SHA256[model_id])
