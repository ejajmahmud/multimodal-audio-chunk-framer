"""Multimodal Audio Chunk Framer for PCM16 16kHz/24kHz streaming diagnostics and slicing."""
from .core import (
    AudioChunkFramer,
    AudioChunkMetrics,
    AudioFramerError,
    FramedAudioReport,
    analyze_and_frame_audio,
)

__version__ = "0.1.0"
__all__ = [
    "AudioChunkFramer",
    "AudioChunkMetrics",
    "AudioFramerError",
    "FramedAudioReport",
    "analyze_and_frame_audio",
]
