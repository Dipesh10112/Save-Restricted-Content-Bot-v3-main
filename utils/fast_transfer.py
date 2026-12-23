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

PART_SIZE = 512 * 1024  # 512 KB — valid for both GetFile and SaveBigFilePart
MIN_PARALLEL_SIZE = 2 * 1024 * 1024  # Use parallel workers for files >= 2 MB
BIG_FILE_THRESHOLD = 10 * 1024 * 1024  # Telegram requires SaveBigFilePart > 10 MB


def _get_media_object(message):
    for attr in ("video", "document", "audio", "voice", "video_note", "photo"):
        obj = getattr(message, attr, None)
        if obj is not None:
            return attr, obj
    return None, None


def _build_input_location(decoded: FileId):
    if decoded.file_type in (FileType.PHOTO, FileType.THUMBNAIL, FileType.CHAT_PHOTO):
        return raw.types.InputPhotoFileLocation(
            id=decoded.media_id,
            access_hash=decoded.access_hash,
            file_reference=decoded.file_reference,
            thumb_size=decoded.thumbnail_size or "",
        )
    return raw.types.InputDocumentFileLocation(
        id=decoded.media_id,
        access_hash=decoded.access_hash,
        file_reference=decoded.file_reference,
        thumb_size="",
    )


async def _open_media_sessions(client, dc_id: int, count: int) -> list[Session]:
    """Open `count` parallel is_media=True MTProto sessions connected to dc_id."""
    current_dc = await client.storage.dc_id()
    test_mode = await client.storage.test_mode()
    sessions: list[Session] = []

    try:
        if dc_id == current_dc:
            auth_key = await client.storage.auth_key()
            for _ in range(count):
                s = Session(client, dc_id, auth_key, test_mode, is_media=True)
                await s.start()
                sessions.append(s)
        else:
            dc_keys = getattr(client, "_fast_dc_keys", None)
            if dc_keys is None:
                dc_keys = {}
                setattr(client, "_fast_dc_keys", dc_keys)
            auth_key = dc_keys.get(dc_id)
            if auth_key is None:
                auth_key = await Auth(client, dc_id, test_mode).create()
                dc_keys[dc_id] = auth_key

            exported = await client.invoke(raw.functions.auth.ExportAuthorization(dc_id=dc_id))
            first = Session(client, dc_id, auth_key, test_mode, is_media=True)
            await first.start()
            sessions.append(first)
            await first.invoke(
                raw.functions.auth.ImportAuthorization(id=exported.id, bytes=exported.bytes)
            )

            for _ in range(count - 1):
                s = Session(client, dc_id, auth_key, test_mode, is_media=True)
                await s.start()
                sessions.append(s)
        return sessions
    except Exception:
        await _close_sessions(sessions)
        raise


async def _close_sessions(sessions: list[Session]):
    for s in sessions:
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
    """Download media in parallel using `workers` MTProto media sessions; falls back cleanly."""
    media_type, media = _get_media_object(message)
    if not media or not getattr(media, "file_id", None):
        return await client.download_media(message, file_name=file_name, progress=progress, progress_args=progress_args)

    file_size = int(getattr(media, "file_size", 0) or 0)
    if file_size < MIN_PARALLEL_SIZE:
        return await client.download_media(message, file_name=file_name, progress=progress, progress_args=progress_args)

    abs_path = os.path.abspath(file_name)
    os.makedirs(os.path.dirname(abs_path) or ".", exist_ok=True)
    sessions: list[Session] = []

    try:
        decoded = FileId.decode(media.file_id)
        location = _build_input_location(decoded)
        total_parts = math.ceil(file_size / PART_SIZE)
        worker_count = max(1, min(workers, total_parts))

        sessions = await _open_media_sessions(client, decoded.dc_id, worker_count)

        # Pre-allocate file on disk so workers can write directly at their offset
        with open(abs_path, "wb") as f:
            f.truncate(file_size)

        queue: asyncio.Queue[int] = asyncio.Queue()
        for part_idx in range(total_parts):
            queue.put_nowait(part_idx)

        done_bytes = 0
        progress_lock = asyncio.Lock()
        fh = open(abs_path, "r+b")

        async def _worker(session: Session):
            nonlocal done_bytes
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
                        chunk = res.bytes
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
                        await asyncio.sleep(0.5)

                if not chunk:
                    raise IOError(f"Empty chunk returned at offset {offset}")
                async with progress_lock:
                    fh.seek(offset)
                    fh.write(chunk)
                    done_bytes += len(chunk)
                    cur = done_bytes
                await _safe_call_progress(progress, cur, file_size, progress_args)

        try:
            await asyncio.gather(*(_worker(s) for s in sessions))
        finally:
            fh.close()

        if os.path.getsize(abs_path) != file_size:
            raise IOError("Downloaded file size mismatch")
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
    """Upload file in parallel using `workers` MTProto media sessions. Returns InputFile/InputFileBig."""
    file_size = os.path.getsize(file_path)
    total_parts = math.ceil(file_size / PART_SIZE)
    is_big = file_size > BIG_FILE_THRESHOLD
    file_id = client.rnd_id()
    basename = os.path.basename(file_path)
    dc_id = await client.storage.dc_id()
    worker_count = max(1, min(workers, total_parts))

    sessions = await _open_media_sessions(client, dc_id, worker_count)
    try:
        queue: asyncio.Queue[int] = asyncio.Queue()
        for part_idx in range(total_parts):
            queue.put_nowait(part_idx)

        done_bytes = 0
        progress_lock = asyncio.Lock()
        file_lock = asyncio.Lock()
        fh = open(file_path, "rb")

        async def _worker(session: Session):
            nonlocal done_bytes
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
                        await asyncio.sleep(0.5)

                async with progress_lock:
                    done_bytes += len(chunk)
                    cur = done_bytes
                await _safe_call_progress(progress, cur, file_size, progress_args)

        try:
            await asyncio.gather(*(_worker(s) for s in sessions))
        finally:
            fh.close()

        if is_big:
            return raw.types.InputFileBig(id=file_id, parts=total_parts, name=basename)
        md5_hex = await asyncio.to_thread(_compute_md5, file_path)
        return raw.types.InputFile(id=file_id, parts=total_parts, name=basename, md5_checksum=md5_hex)
    finally:
        await _close_sessions(sessions)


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
