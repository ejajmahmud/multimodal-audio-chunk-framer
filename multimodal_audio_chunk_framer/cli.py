"""CLI entrypoint for multimodal-audio-chunk-framer."""
import argparse
import base64
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import AudioFramerError, analyze_and_frame_audio


def _demo_payload() -> Dict[str, Any]:
    sr = 16000
    tone = [int(14000 * math.sin(2.0 * math.pi * 440.0 * i / sr)) for i in range(480)]
    silence = [0] * 320
    tone_b64 = base64.b64encode(struct.pack(f"<{len(tone)}h", *tone)).decode("ascii")
    sil_b64 = base64.b64encode(struct.pack(f"<{len(silence)}h", *silence)).decode("ascii")
    return {
        "sample_rate": sr,
        "frame_ms": 20,
        "silence_dbfs": -45.0,
        "pad_final": True,
        "chunks": [tone_b64, sil_b64],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="multimodal-audio-chunk-framer",
        description="Slice and analyze PCM16 16kHz/24kHz audio chunks with stdlib DSP metrics.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in 16kHz tone+silence framing demo")
    parser.add_argument("--input", type=str, help="Path to JSON audio chunks payload")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    if args.demo:
        report = analyze_and_frame_audio(_demo_payload())
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            print(
                f"sr={report.sample_rate}Hz frame={report.frame_ms}ms frames={report.frame_count} "
                f"silent={report.silent_frames} clipped={report.clipped_frames}"
            )
        return 0

    if not args.input:
        parser.error("Provide --input <path> or --demo")

    try:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        report = analyze_and_frame_audio(payload)
    except (OSError, json.JSONDecodeError, TypeError, ValueError, AudioFramerError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(
            f"sr={report.sample_rate}Hz frame={report.frame_ms}ms frames={report.frame_count} "
            f"silent={report.silent_frames} clipped={report.clipped_frames}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
