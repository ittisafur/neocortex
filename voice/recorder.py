from __future__ import annotations

import asyncio
import io
import logging
import shutil
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Optional

from api_client import worker_configured, worker_request

logger = logging.getLogger("neocortex-recorder")

# Per-file POST budget. Uploads run concurrently, so the whole flush is about
# one upload long; tools.RECORDING_UPLOAD_TIMEOUT_SECONDS bounds the total.
UPLOAD_REQUEST_TIMEOUT_SECONDS = 25.0
FFMPEG_TIMEOUT_SECONDS = 45.0


def release_audio_stream_subscription(stream: Any) -> None:
    """Drop an rtc.AudioStream's subscription on the process-wide FFI queue.

    AudioStream._run only unsubscribes when it reads end-of-stream. If its task
    is cancelled first (the job loop shutting down cancels every task), the
    subscription stays behind bound to a closed loop, and every later frame
    for that stream logs "error putting to queue: Event loop is closed".
    Unsubscribing a queue that is already gone is a no-op.
    """
    queue = getattr(stream, "_ffi_queue", None)
    if queue is None:
        return
    try:
        from livekit.rtc._ffi_client import FfiClient

        FfiClient.instance.queue.unsubscribe(queue)
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("ffi unsubscribe failed: %s", exc)


async def close_audio_stream(stream: Any) -> None:
    """aclose() an rtc.AudioStream and always release its FFI subscription.

    aclose() disposes the native handle before it awaits, so the stream stops
    producing frames even if the await is cancelled.
    """
    if stream is None:
        return
    try:
        await stream.aclose()
    except (asyncio.CancelledError, Exception) as exc:
        logger.debug("AudioStream close: %r", exc)
    finally:
        release_audio_stream_subscription(stream)


def _kind_for(identity: str) -> str:
    low = (identity or "").lower()
    if low.startswith("sip_") or low.startswith("browser-") or low == "lead":
        return "lead"
    return "jake"


def _frame_pcm(frame: Any) -> tuple[bytes, int]:
    data = getattr(frame, "data", None)
    rate = int(getattr(frame, "sample_rate", 0) or 0)
    channels = int(getattr(frame, "num_channels", 1) or 1)
    if not data:
        return b"", rate
    raw = data.tobytes() if isinstance(data, memoryview) else bytes(data)
    if channels > 1:
        samples = memoryview(raw).cast("h")
        raw = samples[0::channels].tobytes()
    return raw, rate


def _pcm_voiced(pcm: bytes, rate: int, min_rms: float = 400, min_ms: int = 250) -> bool:
    if len(pcm) < 4:
        return False
    samples = memoryview(pcm).cast("h")
    win = max(1, int((rate or 16000) * min_ms / 1000))
    for i in range(0, len(samples), win):
        chunk = samples[i : i + win]
        if not chunk:
            continue
        rms = (sum(int(s) * int(s) for s in chunk) / len(chunk)) ** 0.5
        if rms > min_rms:
            return True
    return False


def _stt_instance(language: str = "en-US") -> Any:
    if str(language or "").lower().startswith("bn"):
        try:
            from livekit.plugins import google

            for model in ("chirp_3", "chirp"):
                for extra in ({"languages": "bn-IN", "detect_language": False}, {"language": "bn-IN"}):
                    try:
                        return google.STT(model=model, **extra)
                    except TypeError:
                        continue
                    except Exception:
                        continue
        except Exception:
            return None
        return None
    try:
        from livekit.agents import inference

        return inference.STT(model="deepgram/nova-3", language="en")
    except Exception:
        return None


def _event_text(ev: Any) -> str:
    alts = getattr(ev, "alternatives", None) or []
    if alts:
        return str(getattr(alts[0], "text", "") or "").strip()
    return str(getattr(ev, "transcript", "") or "").strip()


def _is_final_event(ev: Any) -> bool:
    typ = getattr(ev, "type", None)
    name = str(getattr(typ, "name", typ) or "").upper()
    return "FINAL" in name and "INTERIM" not in name


async def transcribe_pcm(pcm: bytes, rate: int, language: str = "en-US") -> list[str]:
    """Full offline STT of captured PCM — not VAD-gated live turns."""
    if not pcm or not _pcm_voiced(pcm, rate or 16000):
        return []
    stt = _stt_instance(language)
    if stt is None:
        return []
    try:
        from livekit import rtc
    except Exception as exc:
        logger.warning("STT rtc import failed: %s", exc)
        return []
    stream = None
    try:
        stream = stt.stream()
        hop = max(1, int(rate or 16000) // 5)
        samples = memoryview(pcm).cast("h")
        for i in range(0, len(samples), hop):
            chunk = samples[i : i + hop].tobytes()
            n = len(chunk) // 2
            if n <= 0:
                continue
            stream.push_frame(
                rtc.AudioFrame(data=chunk, sample_rate=rate or 16000, num_channels=1, samples_per_channel=n)
            )
        end = getattr(stream, "end_input", None)
        if callable(end):
            end()
        lines: list[str] = []
        async for ev in stream:
            if not _is_final_event(ev):
                continue
            text = _event_text(ev)
            if text:
                lines.append(text)
        return lines
    except Exception as exc:
        logger.warning("full STT failed: %s", exc)
        return []
    finally:
        if stream is not None:
            closer = getattr(stream, "aclose", None)
            if callable(closer):
                try:
                    await closer()
                except Exception:
                    pass


class CallRecorder:
    def __init__(self, room_name: str, phone: str = "", language: str = "en-US") -> None:
        self.room_name = room_name
        self.phone = phone
        self.language = language or "en-US"
        self._pcm: dict[str, bytearray] = {}
        self._rate: dict[str, int] = {}
        self._tasks: list[asyncio.Task] = []
        # Open rtc.AudioStreams; each must be closed before the job loop ends.
        self._streams: set[Any] = set()
        self._closed = False
        self._seen: set[str] = set()
        self._stopped = False
        self._uploaded = False
        self._rio: Any = None
        self._rio_path: Optional[Path] = None
        self._t0 = time.monotonic()
        self._segments: list[tuple[str, str]] = []
        self._flush_task: Optional[asyncio.Future] = None
        self.upload_errors: list[str] = []

    def attach(self, room: Any) -> None:
        try:
            room.on("track_subscribed", self._on_subscribed)
        except Exception as exc:
            logger.warning("track_subscribed hook failed: %s", exc)
        try:
            room.on("local_track_published", self._on_local_published)
        except Exception:
            pass
        try:
            local = getattr(room, "local_participant", None)
            if local is not None:
                local.on("track_published", self._on_local_published)
        except Exception as exc:
            logger.warning("local track_published hook failed: %s", exc)
        self._hook_existing(room)

    async def attach_session(self, session: Any) -> None:
        """Tap Jake's output and the lead input after AgentSession.start."""
        if self._rio is not None:
            try:
                await self._rio.aclose()
            except Exception:
                pass
            self._rio = None
        inp = out = None
        for _ in range(80):
            inp = getattr(getattr(session, "input", None), "audio", None)
            out = getattr(getattr(session, "output", None), "audio", None)
            if inp and out:
                break
            await asyncio.sleep(0.05)
        if inp and out:
            try:
                from livekit.agents.voice.recorder_io import RecorderIO

                rio = RecorderIO(agent_session=session)
                session.input.audio = rio.record_input(inp)
                session.output.audio = rio.record_output(out)
                path = Path("/tmp") / f"{self.room_name}.ogg"
                await rio.start(output_path=path)
                self._rio = rio
                self._rio_path = path
                logger.info("RecorderIO started %s", path)
                return
            except Exception as exc:
                logger.warning("RecorderIO unavailable: %s", exc)
        self._wrap_output(session)
        logger.info("session output tap attached")

    def _wrap_output(self, session: Any) -> None:
        out = getattr(getattr(session, "output", None), "audio", None)
        if out is None:
            return
        orig = getattr(out, "capture_frame", None)
        if orig is None or getattr(orig, "_neocortex_tapped", False):
            return

        async def capture(frame: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                self._append_frame("jake", frame)
            except Exception:
                pass
            result = orig(frame, *args, **kwargs)
            if asyncio.iscoroutine(result):
                return await result
            return result

        capture._neocortex_tapped = True  # type: ignore[attr-defined]
        out.capture_frame = capture

    def _append_frame(self, identity: str, frame: Any) -> None:
        if self._stopped:
            return
        raw, rate = _frame_pcm(frame)
        if not raw:
            return
        self._pcm.setdefault(identity, bytearray()).extend(raw)
        if rate:
            self._rate[identity] = rate

    def _hook_existing(self, room: Any) -> None:
        participants = [getattr(room, "local_participant", None)]
        participants.extend((getattr(room, "remote_participants", {}) or {}).values())
        for participant in participants:
            if participant is None:
                continue
            pubs = getattr(participant, "track_publications", {}) or {}
            for pub in pubs.values():
                track = getattr(pub, "track", None)
                identity = getattr(participant, "identity", "") or ""
                if track is not None:
                    self._start(track, identity)

    def _on_subscribed(self, track: Any, *_args: Any) -> None:
        identity = ""
        if len(_args) >= 2:
            identity = getattr(_args[1], "identity", "") or ""
        self._start(track, identity)

    def _on_local_published(self, publication: Any, *_args: Any) -> None:
        track = getattr(publication, "track", None)
        identity = "jake"
        participant = _args[0] if _args else None
        if participant is not None:
            identity = getattr(participant, "identity", "") or "jake"
        if track is not None:
            self._start(track, identity)

    def _start(self, track: Any, identity: str) -> None:
        if self._stopped:
            return
        kind = getattr(track, "kind", None)
        kind_name = str(kind).lower() if kind is not None else ""
        if "audio" not in kind_name and getattr(kind, "value", None) not in (1, "AUDIO", "audio"):
            try:
                from livekit import rtc

                if kind != rtc.TrackKind.KIND_AUDIO:
                    return
            except Exception:
                if "audio" not in kind_name:
                    return
        key = identity or "unknown"
        sid = getattr(track, "sid", "") or key
        if sid in self._seen:
            return
        self._seen.add(sid)
        self._pcm.setdefault(key, bytearray())
        task = asyncio.create_task(self._pump(track, key))
        self._tasks.append(task)

    async def _pump(self, track: Any, identity: str) -> None:
        if self._stopped:
            return
        try:
            from livekit import rtc

            stream = rtc.AudioStream.from_track(track=track) if hasattr(rtc.AudioStream, "from_track") else rtc.AudioStream(track)
        except Exception as exc:
            logger.warning("AudioStream failed for %s: %s", identity, exc)
            return
        self._streams.add(stream)
        try:
            async for event in stream:
                if self._stopped:
                    break
                self._append_frame(identity, getattr(event, "frame", event))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("audio pump ended for %s: %s", identity, exc)
        finally:
            # Never leave the stream to the loop shutdown: see close_audio_stream.
            self._streams.discard(stream)
            await close_audio_stream(stream)

    async def aclose(self) -> None:
        """Stop capture and close every AudioStream and the RecorderIO. Idempotent.

        Must run while the job's event loop is alive (flush, entrypoint exit,
        shutdown callback). Captured PCM is kept for the upload.
        """
        self._stopped = True
        if self._closed:
            return
        self._closed = True
        if self._rio is not None:
            try:
                await self._rio.aclose()
            except Exception as exc:
                logger.warning("RecorderIO close failed: %r", exc)
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        # Streams whose pump never got to its finally (or never started).
        for stream in list(self._streams):
            self._streams.discard(stream)
            await close_audio_stream(stream)

    def _wav_bytes(self, pcm: bytes, rate: int) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate or 16000)
            wav.writeframes(pcm)
        return buf.getvalue()

    def jake_voiced(self, min_rms: float = 400, min_ms: int = 250) -> bool:
        return self._kind_voiced("jake", min_rms, min_ms)

    def lead_voiced(self, min_rms: float = 400, min_ms: int = 250) -> bool:
        return self._kind_voiced("lead", min_rms, min_ms)

    def _kind_voiced(self, kind: str, min_rms: float, min_ms: int) -> bool:
        pcm = b""
        rate = 16000
        for identity, buf in self._pcm.items():
            if _kind_for(identity) != kind or not buf:
                continue
            if len(buf) >= len(pcm):
                pcm = bytes(buf)
                rate = self._rate.get(identity, rate)
        return _pcm_voiced(pcm, rate, min_rms, min_ms)

    def merged_transcript(self, live: str = "") -> str:
        if not self._segments:
            return live or ""
        lines = []
        for kind, text in self._segments:
            speaker = "Jake" if kind == "jake" else "Lead"
            cleaned = " ".join((text or "").split())
            if cleaned:
                lines.append(f"{speaker}: {cleaned}")
        if not lines:
            return live or ""
        if not any(kind == "jake" for kind, _ in self._segments):
            live_jake = [ln for ln in (live or "").splitlines() if ln.startswith("Jake:")]
            return "\n".join(live_jake + lines)
        return "\n".join(lines)

    async def _transcribe_captured(self) -> None:
        if self._segments:
            return
        by_kind: dict[str, tuple[bytes, int]] = {}
        for identity, pcm in self._pcm.items():
            if not pcm:
                continue
            kind = _kind_for(identity)
            rate = self._rate.get(identity, 16000)
            if kind not in by_kind or len(pcm) > len(by_kind[kind][0]):
                by_kind[kind] = (bytes(pcm), rate)
        for kind in ("jake", "lead"):
            pair = by_kind.get(kind)
            if not pair:
                continue
            pcm, rate = pair
            try:
                texts = await asyncio.wait_for(transcribe_pcm(pcm, rate, self.language), timeout=45)
            except Exception as exc:
                logger.warning("transcribe %s failed: %s", kind, exc)
                continue
            for text in texts:
                self._segments.append((kind, text))
            if texts:
                logger.info("full STT %s: %s line(s)", kind, len(texts))

    def _mix(self) -> Optional[bytes]:
        if not self._pcm:
            return None
        rate = next(iter(self._rate.values()), 16000)
        chunks = [bytes(buf) for buf in self._pcm.values() if buf]
        if not chunks:
            return None
        if len(chunks) == 1:
            return self._wav_bytes(chunks[0], rate)
        frames = [memoryview(c).cast("h") for c in chunks]
        length = max(len(f) for f in frames)
        mixed = bytearray(length * 2)
        import struct

        for i in range(length):
            total = 0
            count = 0
            for frame in frames:
                if i < len(frame):
                    total += int(frame[i])
                    count += 1
            sample = int(total / count) if count else 0
            sample = max(-32768, min(32767, sample))
            struct.pack_into("<h", mixed, i * 2, sample)
        return self._wav_bytes(bytes(mixed), rate)

    async def _rio_mono_wav(self) -> Optional[bytes]:
        """Downmix RecorderIO's stereo OGG to mono WAV with an async ffmpeg subprocess.

        Runs outside the event loop (no blocking subprocess.run); temp files are
        removed afterwards.
        """
        path = self._rio_path
        if not path or not path.exists() or path.stat().st_size <= 0:
            return None
        exe = shutil.which("ffmpeg")
        if not exe:
            logger.warning("ogg downmix skipped: ffmpeg is not installed")
            return None
        out = Path(tempfile.gettempdir()) / f"{self.room_name}-mono.wav"
        try:
            proc = await asyncio.create_subprocess_exec(
                exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(path), "-ac", "1", "-ar", "48000", str(out),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, err = await asyncio.wait_for(proc.communicate(), timeout=FFMPEG_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                logger.warning("ogg downmix skipped: ffmpeg timed out after %.0fs", FFMPEG_TIMEOUT_SECONDS)
                return None
            if proc.returncode == 0 and out.exists() and out.stat().st_size > 44:
                return await asyncio.to_thread(out.read_bytes)
            tail = (err or b"").decode("utf-8", "replace").strip()[-200:]
            logger.warning("ogg downmix failed (rc=%s): %s", proc.returncode, tail)
        except Exception as exc:
            logger.warning("ogg downmix skipped: %s", exc)
        finally:
            for tmp in (out, path):
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return None

    async def flush_and_upload(self, *, transcribe: bool = False) -> int:
        """Stop capture and upload jake/lead/mix WAVs once.

        Single-flight: the hang-up path and the job shutdown callback may both
        call this; later callers join the in-flight upload instead of racing it.
        The returned count excludes failures; their reasons (repr, HTTP status,
        body snippet) are in `upload_errors`.

        Offline STT (`transcribe=True`) is off by default: the call log is now
        written before the flush, so its transcript can no longer use the
        result, and it used to eat the whole upload budget (the 2026-12-07
        test call timed out after 20 s; the lead WAV landed 35 s in).
        """
        if self._flush_task is None:
            self._flush_task = asyncio.ensure_future(self._flush_and_upload(transcribe))
        return await asyncio.shield(self._flush_task)

    def _build_payloads(self, rio_mix: Optional[bytes] = None) -> list[tuple[str, bytes, str]]:
        """CPU work (WAV encode, fallback mix); run off the event loop via to_thread."""
        by_kind: dict[str, tuple[bytes, int]] = {}
        for identity, pcm in self._pcm.items():
            if not pcm:
                continue
            kind = _kind_for(identity)
            rate = self._rate.get(identity, 16000)
            if kind not in by_kind or len(pcm) > len(by_kind[kind][0]):
                by_kind[kind] = (bytes(pcm), rate)
        payloads: list[tuple[str, bytes, str]] = []
        for kind, (pcm, rate) in by_kind.items():
            payloads.append((kind, self._wav_bytes(pcm, rate), "audio/wav"))
        mix = rio_mix or self._mix()
        if mix:
            payloads.append(("mix", mix, "audio/wav"))
        return payloads

    async def _upload_one(self, kind: str, blob: bytes, content_type: str) -> None:
        import base64

        await worker_request(
            "POST",
            "/internal/recordings",
            {
                "room": self.room_name,
                "phone": self.phone,
                "kind": kind,
                "filename": f"{kind}.ogg" if content_type == "audio/ogg" else f"{kind}.wav",
                "content_type": content_type,
                "data_base64": base64.b64encode(blob).decode("ascii"),
            },
            timeout=UPLOAD_REQUEST_TIMEOUT_SECONDS,
        )

    async def _flush_and_upload(self, transcribe: bool) -> int:
        if self._uploaded:
            return 0
        self.upload_errors = []
        await self.aclose()
        if transcribe:
            await self._transcribe_captured()
        if not worker_configured():
            return 0
        rio_mix = await self._rio_mono_wav()
        payloads = await asyncio.to_thread(self._build_payloads, rio_mix)
        if not payloads:
            logger.info("no call audio captured — nothing to upload")
            return 0
        results = await asyncio.gather(
            *(self._upload_one(kind, blob, ctype) for kind, blob, ctype in payloads),
            return_exceptions=True,
        )
        uploaded = 0
        for (kind, blob, _ctype), result in zip(payloads, results):
            if isinstance(result, BaseException):
                msg = f"{kind} ({len(blob)} B): {result!r}"
                self.upload_errors.append(msg)
                logger.warning("upload %s", msg)
            else:
                uploaded += 1
        if uploaded:
            self._uploaded = True
        return uploaded
