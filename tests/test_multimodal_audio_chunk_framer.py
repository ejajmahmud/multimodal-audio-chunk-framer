import base64
import io
import json
import math
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from multimodal_audio_chunk_framer import (
    AudioChunkFramer,
    AudioFramerError,
    analyze_and_frame_audio,
)
from multimodal_audio_chunk_framer.cli import main


class TestMultimodalAudioChunkFramer(unittest.TestCase):
    def test_24khz_20ms_slicing_and_remainder_flush(self):
        framer = AudioChunkFramer(sample_rate=24000, frame_ms=20)
        self.assertEqual(framer.samples_per_frame, 480)
        chunk1 = [1000] * 300
        chunk2 = [1000] * 300
        self.assertEqual(framer.push_samples(chunk1), [])
        frames = framer.push_samples(chunk2)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].num_samples, 480)
        self.assertEqual(framer.remainder_samples, 120)
        tail = framer.flush(pad_zero=True)
        self.assertIsNotNone(tail)
        self.assertEqual(tail.num_samples, 480)

    def test_rms_dbfs_and_silence_detection(self):
        framer = AudioChunkFramer(sample_rate=16000, frame_ms=20, silence_dbfs=-45.0)
        silent_frames = framer.push_samples([0] * 320)
        self.assertTrue(silent_frames[0].is_silent)
        self.assertEqual(silent_frames[0].rms_dbfs, -96.0)

        tone = [int(16384 * math.sin(2.0 * math.pi * 1000.0 * i / 16000)) for i in range(320)]
        tone_frames = framer.push_samples(tone)
        self.assertFalse(tone_frames[0].is_silent)
        self.assertGreater(tone_frames[0].rms_dbfs, -12.0)

    def test_clipping_ratio_and_zcr(self):
        framer = AudioChunkFramer(sample_rate=16000, frame_ms=20)
        alt = [32767 if i % 2 == 0 else -32768 for i in range(320)]
        frames = framer.push_samples(alt)
        self.assertEqual(frames[0].clipping_ratio, 1.0)
        self.assertEqual(frames[0].zero_crossing_rate, 1.0)

    def test_base64_push_roundtrip(self):
        raw = struct.pack("<320h", *([5000] * 320))
        b64 = base64.b64encode(raw).decode("ascii")
        framer = AudioChunkFramer(sample_rate=16000, frame_ms=20)
        frames = framer.push_base64(b64)
        self.assertEqual(len(frames), 1)
        self.assertEqual(base64.b64decode(frames[0].pcm16_base64), raw)

    def test_invalid_inputs_raise(self):
        with self.assertRaises(AudioFramerError):
            AudioChunkFramer(sample_rate=12345)
        framer = AudioChunkFramer()
        with self.assertRaises(AudioFramerError):
            framer.push_bytes(b"\x00\x01\x02")
        with self.assertRaises(AudioFramerError):
            framer.push_base64("not-valid-base64!!!")

    def test_cli_demo_and_input(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--demo", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["frame_count"], 3)
        self.assertEqual(data["silent_frames"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "audio.json"
            p.write_text(json.dumps({"sample_rate": 16000, "frame_ms": 20, "chunks": [[0] * 320]}), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = main(["--input", str(p), "--json"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["silent_frames"], 1)
