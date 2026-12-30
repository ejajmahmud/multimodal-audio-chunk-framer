"""Stdlib PCM16 audio chunk framing, RMS dBFS, clipping ratio, and silence detection."""
import base64
import binascii
import math
import struct
from dataclasses import asdict, dataclass
from typing import Any, Dict, FrozenSet, List, Optional, Sequence


SUPPORTED_SAMPLE_RATES: FrozenSet[int] = frozenset({8000, 16000, 24000, 44100, 48000})


class AudioFramerError(ValueError):
    """Raised when audio parameters or PCM16 byte payloads are invalid."""


@dataclass(frozen=True)
class AudioChunkMetrics:
    """Acoustic diagnostics for a single fixed-duration PCM16 frame."""

    frame_index: int
    num_samples: int
    duration_ms: float
    rms_dbfs: float
    peak_dbfs: float
    clipping_ratio: float
    zero_crossing_rate: float
    is_silent: bool
    pcm16_base64: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FramedAudioReport:
    """Aggregate report for framed PCM16 audio."""

    sample_rate: int
    frame_ms: int
    samples_per_frame: int
    total_samples: int
    total_duration_ms: float
    frame_count: int
    silent_frames: int
    clipped_frames: int
    silence_ratio: float
    remainder_samples: int
    frames: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _samples_to_dbfs(value: float) -> float:
    if value <= 0.0:
        return -96.0
    return round(max(-96.0, 20.0 * math.log10(value / 32768.0)), 3)


def analyze_pcm16_samples(
    samples: Sequence[int],
    frame_index: int,
    sample_rate: int,
    silence_dbfs: float = -45.0,
    clip_threshold: float = 0.99,
) -> AudioChunkMetrics:
    """Compute RMS dBFS, peak dBFS, clipping ratio, ZCR, and silence flag for PCM16 samples."""
    n = len(samples)
    if n == 0:
        raise AudioFramerError("Cannot analyze an empty audio frame.")
    sum_sq = 0.0
    peak = 0
    clip_limit = int(32767 * clip_threshold)
    clipped = 0
    zcr_count = 0
    prev = samples[0]
    for idx, s in enumerate(samples):
        if s < -32768 or s > 32767:
            raise AudioFramerError(f"PCM16 sample out of range [-32768, 32767]: {s}")
        abs_s = abs(s)
        sum_sq += s * s
        if abs_s > peak:
            peak = abs_s
        if abs_s >= clip_limit:
            clipped += 1
        if idx > 0 and ((prev < 0 <= s) or (prev >= 0 > s)):
            zcr_count += 1
        prev = s

    rms = math.sqrt(sum_sq / n)
    rms_dbfs = _samples_to_dbfs(rms)
    peak_dbfs = _samples_to_dbfs(float(peak))
    raw_bytes = struct.pack(f"<{n}h", *samples)
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return AudioChunkMetrics(
        frame_index=frame_index,
        num_samples=n,
        duration_ms=round((n / sample_rate) * 1000.0, 3),
        rms_dbfs=rms_dbfs,
        peak_dbfs=peak_dbfs,
        clipping_ratio=round(clipped / n, 6),
        zero_crossing_rate=round(zcr_count / max(1, n - 1), 6),
        is_silent=rms_dbfs <= silence_dbfs,
        pcm16_base64=b64,
    )


class AudioChunkFramer:
    """Buffers arbitrary PCM16 chunks and slices fixed-duration frames with DSP metrics."""

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_ms: int = 20,
        silence_dbfs: float = -45.0,
        clip_threshold: float = 0.99,
    ) -> None:
        if sample_rate not in SUPPORTED_SAMPLE_RATES:
            raise AudioFramerError(f"Unsupported sample_rate {sample_rate}; choose from {sorted(SUPPORTED_SAMPLE_RATES)}.")
        if frame_ms <= 0 or (sample_rate * frame_ms) % 1000 != 0:
            raise AudioFramerError("frame_ms must produce an exact integer sample count for sample_rate.")
        if not (0.5 <= clip_threshold <= 1.0):
            raise AudioFramerError("clip_threshold must be in [0.5, 1.0].")
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.samples_per_frame = (sample_rate * frame_ms) // 1000
        self.silence_dbfs = silence_dbfs
        self.clip_threshold = clip_threshold
        self._buffer: List[int] = []
        self._frame_index = 0
        self._total_samples = 0

    @property
    def remainder_samples(self) -> int:
        return len(self._buffer)

    @property
    def total_samples(self) -> int:
        return self._total_samples

    def push_samples(self, samples: Sequence[int]) -> List[AudioChunkMetrics]:
        """Push signed 16-bit integer samples and return any completed frames."""
        for s in samples:
            if not isinstance(s, int) or s < -32768 or s > 32767:
                raise AudioFramerError(f"Invalid PCM16 sample: {s}")
        self._buffer.extend(samples)
        self._total_samples += len(samples)

        frames: List[AudioChunkMetrics] = []
        while len(self._buffer) >= self.samples_per_frame:
            chunk = self._buffer[: self.samples_per_frame]
            del self._buffer[: self.samples_per_frame]
            metrics = analyze_pcm16_samples(
                chunk,
                frame_index=self._frame_index,
                sample_rate=self.sample_rate,
                silence_dbfs=self.silence_dbfs,
                clip_threshold=self.clip_threshold,
            )
            self._frame_index += 1
            frames.append(metrics)
        return frames

    def push_bytes(self, raw_pcm: bytes) -> List[AudioChunkMetrics]:
        """Decode little-endian PCM16 bytes and emit completed frames."""
        if not isinstance(raw_pcm, (bytes, bytearray)):
            raise AudioFramerError("raw_pcm must be bytes or bytearray.")
        if len(raw_pcm) % 2 != 0:
            raise AudioFramerError(f"PCM16 byte length must be even, got {len(raw_pcm)}.")
        count = len(raw_pcm) // 2
        if count == 0:
            return []
        samples = struct.unpack(f"<{count}h", raw_pcm)
        return self.push_samples(samples)

    def push_base64(self, b64_pcm: str) -> List[AudioChunkMetrics]:
        """Decode base64-encoded PCM16 bytes and emit completed frames."""
        if not isinstance(b64_pcm, str):
            raise AudioFramerError("b64_pcm must be a string.")
        try:
            raw = base64.b64decode(b64_pcm, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise AudioFramerError("Invalid base64 PCM16 payload.") from exc
        return self.push_bytes(raw)

    def flush(self, pad_zero: bool = True) -> Optional[AudioChunkMetrics]:
        """Flush buffered remainder samples (zero-padding to frame size when pad_zero=True)."""
        if not self._buffer:
            return None
        chunk = list(self._buffer)
        self._buffer.clear()
        if pad_zero and len(chunk) < self.samples_per_frame:
            chunk.extend([0] * (self.samples_per_frame - len(chunk)))
        metrics = analyze_pcm16_samples(
            chunk,
            frame_index=self._frame_index,
            sample_rate=self.sample_rate,
            silence_dbfs=self.silence_dbfs,
            clip_threshold=self.clip_threshold,
        )
        self._frame_index += 1
        return metrics


def analyze_and_frame_audio(payload: Dict[str, Any]) -> FramedAudioReport:
    """Process a JSON payload with base64 chunks or sample arrays and return FramedAudioReport."""
    if not isinstance(payload, dict):
        raise AudioFramerError("Payload must be a JSON object.")
    sample_rate = int(payload.get("sample_rate", 16000))
    frame_ms = int(payload.get("frame_ms", 20))
    silence_dbfs = float(payload.get("silence_dbfs", -45.0))
    pad_final = bool(payload.get("pad_final", False))

    framer = AudioChunkFramer(sample_rate=sample_rate, frame_ms=frame_ms, silence_dbfs=silence_dbfs)
    all_frames: List[AudioChunkMetrics] = []
    for chunk in payload.get("chunks", []):
        if isinstance(chunk, str):
            all_frames.extend(framer.push_base64(chunk))
        elif isinstance(chunk, list):
            all_frames.extend(framer.push_samples([int(v) for v in chunk]))
        else:
            raise AudioFramerError("Each chunk must be a base64 string or list of PCM16 ints.")

    if pad_final:
        tail = framer.flush(pad_zero=True)
        if tail is not None:
            all_frames.append(tail)

    silent_frames = sum(1 for f in all_frames if f.is_silent)
    clipped_frames = sum(1 for f in all_frames if f.clipping_ratio > 0.0)
    silence_ratio = round(silent_frames / len(all_frames), 4) if all_frames else 0.0

    return FramedAudioReport(
        sample_rate=sample_rate,
        frame_ms=frame_ms,
        samples_per_frame=framer.samples_per_frame,
        total_samples=framer.total_samples,
        total_duration_ms=round((framer.total_samples / sample_rate) * 1000.0, 3),
        frame_count=len(all_frames),
        silent_frames=silent_frames,
        clipped_frames=clipped_frames,
        silence_ratio=silence_ratio,
        remainder_samples=framer.remainder_samples,
        frames=[f.to_dict() for f in all_frames],
    )
