# Parallel multi-connection MTProto file transfer for Premium / Owner users.
# Falls back cleanly to standard Pyrogram methods if any raw RPC fails.

import asyncio
import hashlib
import math
import mimetypes
import os
import time
from typing import Callable

from pyrogram import raw
from pyrogram.errors import FloodWait
from pyrogram.file_id import FileId, FileType
from pyrogram.session import Auth, Session

_MEDIA_ATTRS = (
    "document",
    "video",
    "audio",
    "photo",
    "animation",
    "voice",
    "video_note",
    "sticker",
)


def _get_media_object(message):
    """Return (media_type, media_obj) for downloadable media on a Pyrogram Message."""
    if message is None:
        return None, None
    for attr in _MEDIA_ATTRS:
        obj = getattr(message, attr, None)
        if obj is not None:
            return attr, obj
    return None, None


def _build_input_location(decoded: FileId):
    """Build raw InputFileLocation from a decoded Pyrogram FileId."""
    if decoded.file_type == FileType.PHOTO:
        return raw.types.InputPhotoFileLocation(
            id=decoded.media_id,
            access_hash=decoded.access_hash,
            file_reference=decoded.file_reference,
            thumb_size=decoded.thumbnail_size,
        )
    return raw.types.InputDocumentFileLocation(
        id=decoded.media_id,
        access_hash=decoded.access_hash,
        file_reference=decoded.file_reference,
        thumb_size=decoded.thumbnail_size,
    )

PART_SIZE = 512 * 1024  # 512 KB — valid for both GetFile and SaveBigFilePart
MIN_PARALLEL_SIZE = 2 * 1024 * 1024  # Use parallel workers for files >= 2 MB
BIG_FILE_THRESHOLD = 10 * 1024 * 1024  # Telegram requires SaveBigFilePart > 10 MB
MAX_BOT_FILE_BYTES = 1995 * 1024 * 1024  # Telegram bot limit is 2000 MiB (4000 x 512 KB parts)
SAFE_SPLIT_PART_BYTES = 1850 * 1024 * 1024  # Safe part size comfortably under 2000 MiB
_MAX_POOL_PER_KEY = 16


def copy_file_slice(src_path: str, offset: int, length: int, dst_path: str, buf_size: int = 4 * 1024 * 1024) -> None:
    """Copy `length` bytes from `src_path` starting at `offset` into `dst_path` using bounded RAM."""
    remaining = int(length)
    with open(src_path, "rb") as src, open(dst_path, "wb") as dst:
        src.seek(int(offset))
        while remaining > 0:
            chunk = src.read(min(buf_size, remaining))
            if not chunk:
                break
            dst.write(chunk)
            remaining -= len(chunk)

# Pooled media sessions keyed by (id(client), dc_id) to reuse TCP/auth across batch files
_MEDIA_POOL: dict[tuple[int, int], list[Session]] = {}
_POOL_LOCK: asyncio.Lock | None = None
_DC_AUTH_LOCKS: dict[tuple[int, int], asyncio.Lock] = {}


def _get_pool_lock() -> asyncio.Lock:
    global _POOL_LOCK
    if _POOL_LOCK is None:
        _POOL_LOCK = asyncio.Lock()
    return _POOL_LOCK


def _get_dc_auth_lock(client, dc_id: int) -> asyncio.Lock:
    key = (id(client), int(dc_id))
    lock = _DC_AUTH_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _DC_AUTH_LOCKS[key] = lock
    return lock


def _is_session_alive(session: Session) -> bool:
    return bool(
        session is not None
        and getattr(session, "connection", None) is not None
        and getattr(session, "is_started", None) is not None
        and session.is_started.is_set()
    )


async def _ensure_dc_auth_key(client, dc_id: int) -> tuple[bytes, bool, bool]:
    """Return (auth_key, test_mode, needs_import) for dc_id."""
    current_dc = await client.storage.dc_id()
    test_mode = await client.storage.test_mode()
    if dc_id == current_dc:
        return await client.storage.auth_key(), test_mode, False

    dc_keys = getattr(client, "_fast_dc_keys", None)
    if dc_keys is None:
        dc_keys = {}
        setattr(client, "_fast_dc_keys", dc_keys)
    imported = getattr(client, "_fast_dc_imported", None)
    if imported is None:
        imported = set()
        setattr(client, "_fast_dc_imported", imported)

    auth_key = dc_keys.get(dc_id)
    if auth_key is None:
        auth_key = await Auth(client, dc_id, test_mode).create()
        dc_keys[dc_id] = auth_key
        imported.discard(dc_id)

    needs_import = dc_id not in imported
    return auth_key, test_mode, needs_import


async def _start_media_session(client, dc_id: int, auth_key: bytes, test_mode: bool, *, import_auth: bool = False) -> Session:
    s = Session(client, dc_id, auth_key, test_mode, is_media=True)
    await s.start()
    try:
        if import_auth:
            exported = await client.invoke(raw.functions.auth.ExportAuthorization(dc_id=dc_id))
            await s.invoke(
                raw.functions.auth.ImportAuthorization(id=exported.id, bytes=exported.bytes)
            )
            imported = getattr(client, "_fast_dc_imported", None)
            if imported is not None:
                imported.add(dc_id)
        return s
    except Exception:
        try:
            await s.stop()
        except Exception:
            pass
        raise


async def _create_single_media_session(client, dc_id: int) -> Session:
    async with _get_dc_auth_lock(client, dc_id):
        auth_key, test_mode, needs_import = await _ensure_dc_auth_key(client, dc_id)
        try:
            return await _start_media_session(client, dc_id, auth_key, test_mode, import_auth=needs_import)
        except Exception:
            # Clear cached DC key in case remote auth expired and retry once cleanly
            dc_keys = getattr(client, "_fast_dc_keys", None)
            if dc_keys is not None:
                dc_keys.pop(dc_id, None)
            imported = getattr(client, "_fast_dc_imported", None)
            if imported is not None:
                imported.discard(dc_id)
            auth_key, test_mode, needs_import = await _ensure_dc_auth_key(client, dc_id)
            return await _start_media_session(client, dc_id, auth_key, test_mode, import_auth=needs_import)


async def _acquire_media_sessions(client, dc_id: int, count: int) -> list[Session]:
    """Acquire `count` media sessions from pool or create new ones concurrently."""
    key = (id(client), int(dc_id))
    reused: list[Session] = []
    dead: list[Session] = []

    async with _get_pool_lock():
        bucket = _MEDIA_POOL.get(key) or []
        while bucket and len(reused) < count:
            s = bucket.pop()
            if _is_session_alive(s):
                reused.append(s)
            else:
                dead.append(s)
        if not bucket:
            _MEDIA_POOL.pop(key, None)

    if dead:
        await _close_sessions(dead)

    needed = count - len(reused)
    if needed <= 0:
        return reused

    created: list[Session] = []
    try:
        async with _get_dc_auth_lock(client, dc_id):
            auth_key, test_mode, needs_import = await _ensure_dc_auth_key(client, dc_id)
            if needs_import:
                first = await _start_media_session(client, dc_id, auth_key, test_mode, import_auth=True)
                created.append(first)
                needed -= 1
            if needed > 0:
                extra = await asyncio.gather(
                    *(_start_media_session(client, dc_id, auth_key, test_mode, import_auth=False) for _ in range(needed))
                )
                created.extend(extra)
        return reused + created
    except Exception:
        await _close_sessions(reused + created)
        raise


async def _release_media_sessions(client, dc_id: int, sessions: list[Session], *, healthy: bool = True):
    """Return healthy sessions to pool or close them cleanly."""
    if not sessions:
        return
    if not healthy or not getattr(client, "is_connected", False):
        await _close_sessions(sessions)
        return

    key = (id(client), int(dc_id))
    overflow: list[Session] = []
    async with _get_pool_lock():
        bucket = _MEDIA_POOL.setdefault(key, [])
        for s in sessions:
            if _is_session_alive(s) and len(bucket) < _MAX_POOL_PER_KEY:
                bucket.append(s)
            else:
                overflow.append(s)

    if overflow:
        await _close_sessions(overflow)


async def close_client_media_sessions(client):
    """Stop and clear all pooled media sessions belonging to `client`."""
    if client is None:
        return
    cid = id(client)
    to_close: list[Session] = []
    async with _get_pool_lock():
        keys = [k for k in _MEDIA_POOL if k[0] == cid]
        for k in keys:
            to_close.extend(_MEDIA_POOL.pop(k, []))
    for k in [k for k in _DC_AUTH_LOCKS if k[0] == cid]:
        _DC_AUTH_LOCKS.pop(k, None)
    if to_close:
        await _close_sessions(to_close)


async def close_all_fast_sessions():
    """Stop and clear all pooled media sessions across all clients."""
    to_close: list[Session] = []
    async with _get_pool_lock():
        for sessions in _MEDIA_POOL.values():
            to_close.extend(sessions)
        _MEDIA_POOL.clear()
    _DC_AUTH_LOCKS.clear()
    if to_close:
        await _close_sessions(to_close)


async def _close_sessions(sessions: list[Session]):
    for s in sessions:
        if getattr(s, "connection", None) is not None and getattr(s, "is_started", None) is not None and s.is_started.is_set():
            try:
                await s.stop()
            except Exception:
                pass


async def _safe_call_progress(progress: Callable | None, current: int, total: int, progress_args: tuple):
    if not progress:
        return
    try:
        res = progress(current, total, *progress_args)
        if asyncio.iscoroutine(res):
            await res
    except Exception:
        pass


async def fast_download_media(
    client,
    message,
    file_name: str,
    progress: Callable | None = None,
    progress_args: tuple = (),
    workers: int = 8,
) -> str | None:
    """Download media in parallel using pooled MTProto media sessions; falls back cleanly."""
    media_type, media = _get_media_object(message)
    if not media or not getattr(media, "file_id", None):
        return await client.download_media(message, file_name=file_name, progress=progress, progress_args=progress_args)

    file_size = int(getattr(media, "file_size", 0) or 0)
    if file_size < MIN_PARALLEL_SIZE:
        return await client.download_media(message, file_name=file_name, progress=progress, progress_args=progress_args)

    abs_path = os.path.abspath(file_name)
    os.makedirs(os.path.dirname(abs_path) or ".", exist_ok=True)
    sessions: list[Session] = []
    dc_id: int | None = None
    transfer_ok = False

    try:
        decoded = FileId.decode(media.file_id)
        dc_id = decoded.dc_id
        location = _build_input_location(decoded)
        total_parts = math.ceil(file_size / PART_SIZE)
        worker_count = max(1, min(workers, total_parts))

        sessions = await _acquire_media_sessions(client, dc_id, worker_count)

        # Pre-allocate file on disk so workers can write directly at their offset
        with open(abs_path, "wb") as f:
            f.truncate(file_size)

        queue: asyncio.Queue[int] = asyncio.Queue()
        for part_idx in range(total_parts):
            queue.put_nowait(part_idx)

        done_bytes = 0
        progress_lock = asyncio.Lock()
        fh = open(abs_path, "r+b")

        async def _worker(idx: int):
            nonlocal done_bytes
            session = sessions[idx]
            while True:
                try:
                    part_idx = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return

                offset = part_idx * PART_SIZE
                retries = 0
                while True:
                    try:
                        res = await session.invoke(
                            raw.functions.upload.GetFile(
                                location=location,
                                offset=offset,
                                limit=PART_SIZE,
                            )
                        )
                        if not isinstance(res, raw.types.upload.File):
                            raise NotImplementedError("Non-direct upload.File response (CDN redirect)")
                        chunk = res.bytes
                        break
                    except NotImplementedError:
                        raise
                    except FloodWait as fw:
                        retries += 1
                        if retries > 5:
                            raise
                        await asyncio.sleep(fw.value + 0.5)
                    except Exception:
                        retries += 1
                        if retries > 3:
                            raise
                        await _close_sessions([session])
                        session = await _create_single_media_session(client, dc_id)
                        sessions[idx] = session
                        await asyncio.sleep(0.25)

                if not chunk:
                    raise IOError(f"Empty chunk returned at offset {offset}")
                async with progress_lock:
                    fh.seek(offset)
                    fh.write(chunk)
                    done_bytes += len(chunk)
                    cur = done_bytes
                await _safe_call_progress(progress, cur, file_size, progress_args)

        try:
            await asyncio.gather(*(_worker(idx) for idx in range(len(sessions))))
        finally:
            fh.close()

        if os.path.getsize(abs_path) != file_size:
            raise IOError("Downloaded file size mismatch")
        transfer_ok = True
        return abs_path
    except Exception as e:
        print(f"Parallel download fallback to standard Pyrogram: {e}", flush=True)
        if os.path.exists(abs_path):
            try:
                os.remove(abs_path)
            except Exception:
                pass
        return await client.download_media(
            message, file_name=file_name, progress=progress, progress_args=progress_args
        )
    finally:
        if dc_id is not None:
            await _release_media_sessions(client, dc_id, sessions, healthy=transfer_ok)
        else:
            await _close_sessions(sessions)


def _compute_md5(file_path: str) -> str:
    h = hashlib.md5()
    with open(file_path, "rb") as f:
        while True:
            blk = f.read(1024 * 1024)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest()


async def fast_upload_file(
    client,
    file_path: str,
    progress: Callable | None = None,
    progress_args: tuple = (),
    workers: int = 8,
):
    """Upload file in parallel using pooled MTProto media sessions. Returns InputFile/InputFileBig."""
    file_size = os.path.getsize(file_path)
    total_parts = math.ceil(file_size / PART_SIZE)
    is_big = file_size > BIG_FILE_THRESHOLD
    file_id = client.rnd_id()
    basename = os.path.basename(file_path)
    dc_id = await client.storage.dc_id()
    worker_count = max(1, min(workers, total_parts))

    sessions = await _acquire_media_sessions(client, dc_id, worker_count)
    transfer_ok = False
    try:
        queue: asyncio.Queue[int] = asyncio.Queue()
        for part_idx in range(total_parts):
            queue.put_nowait(part_idx)

        done_bytes = 0
        progress_lock = asyncio.Lock()
        file_lock = asyncio.Lock()
        fh = open(file_path, "rb")

        async def _worker(idx: int):
            nonlocal done_bytes
            session = sessions[idx]
            while True:
                try:
                    part_idx = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return

                async with file_lock:
                    fh.seek(part_idx * PART_SIZE)
                    chunk = fh.read(PART_SIZE)

                retries = 0
                while True:
                    try:
                        if is_big:
                            await session.invoke(
                                raw.functions.upload.SaveBigFilePart(
                                    file_id=file_id,
                                    file_part=part_idx,
                                    file_total_parts=total_parts,
                                    bytes=chunk,
                                )
                            )
                        else:
                            await session.invoke(
                                raw.functions.upload.SaveFilePart(
                                    file_id=file_id,
                                    file_part=part_idx,
                                    bytes=chunk,
                                )
                            )
                        break
                    except FloodWait as fw:
                        retries += 1
                        if retries > 5:
                            raise
                        await asyncio.sleep(fw.value + 0.5)
                    except Exception:
                        retries += 1
                        if retries > 3:
                            raise
                        await _close_sessions([session])
                        session = await _create_single_media_session(client, dc_id)
                        sessions[idx] = session
                        await asyncio.sleep(0.25)

                async with progress_lock:
                    done_bytes += len(chunk)
                    cur = done_bytes
                await _safe_call_progress(progress, cur, file_size, progress_args)

        try:
            await asyncio.gather(*(_worker(idx) for idx in range(len(sessions))))
        finally:
            fh.close()

        transfer_ok = True
        if is_big:
            return raw.types.InputFileBig(id=file_id, parts=total_parts, name=basename)
        md5_hex = await asyncio.to_thread(_compute_md5, file_path)
        return raw.types.InputFile(id=file_id, parts=total_parts, name=basename, md5_checksum=md5_hex)
    finally:
        await _release_media_sessions(client, dc_id, sessions, healthy=transfer_ok)


async def fast_send_media(
    client,
    chat_id: int,
    file_path: str,
    caption: str | None = None,
    thumb: str | None = None,
    attributes: list | None = None,
    mime_type: str | None = None,
    reply_to_message_id: int | None = None,
    progress: Callable | None = None,
    progress_args: tuple = (),
    workers: int = 8,
    force_document: bool = False,
):
    """Upload via parallel sessions and send using raw SendMedia."""
    input_file = await fast_upload_file(
        client, file_path, progress=progress, progress_args=progress_args, workers=workers
    )
    peer = await client.resolve_peer(chat_id)
    parsed = await client.parser.parse(caption) if caption else {"message": "", "entities": None}
    guessed_mime = mime_type or mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    thumb_input = await client.save_file(thumb) if (thumb and os.path.exists(thumb)) else None

    attrs = list(attributes or [])
    if not any(isinstance(a, raw.types.DocumentAttributeFilename) for a in attrs):
        attrs.append(raw.types.DocumentAttributeFilename(file_name=os.path.basename(file_path)))

    media = raw.types.InputMediaUploadedDocument(
        file=input_file,
        mime_type=guessed_mime,
        attributes=attrs,
        thumb=thumb_input,
        force_file=force_document,
    )
    reply_to = (
        raw.types.InputReplyToMessage(reply_to_msg_id=int(reply_to_message_id))
        if reply_to_message_id
        else None
    )
    return await client.invoke(
        raw.functions.messages.SendMedia(
            peer=peer,
            media=media,
            message=parsed.get("message") or "",
            entities=parsed.get("entities"),
            random_id=client.rnd_id(),
            reply_to=reply_to,
        )
    )
