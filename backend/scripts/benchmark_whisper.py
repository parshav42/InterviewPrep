"""Compare both Groq Whisper models on a JSON manifest of local reference recordings."""

import argparse
import asyncio
import json
import math
from pathlib import Path
from statistics import median
from time import perf_counter
from unicodedata import category, normalize

import httpx

from app.core.config import get_settings
from app.services.voice_service import (
    SAMPLE_RATE,
    GroqTranscriptionProvider,
    InvalidVoiceAudio,
    WhisperUnavailable,
    decode_recording,
    transcription_prompt,
)

FORMATS = {".wav": "wav", ".ogg": "ogg", ".webm": "matroska", ".mp4": "mov", ".flac": "flac", ".mp3": "mp3"}
MODELS = ("whisper-large-v3", "whisper-large-v3-turbo")


def words(text: str) -> list[str]:
    return "".join(
        char if char.isalnum() or category(char).startswith("M") else " "
        for char in normalize("NFKC", text).casefold()
    ).split()


def word_errors(reference: list[str], hypothesis: list[str]) -> int:
    previous = list(range(len(hypothesis) + 1))
    for index, expected in enumerate(reference, 1):
        row = [index]
        for position, actual in enumerate(hypothesis, 1):
            row.append(min(row[-1] + 1, previous[position] + 1, previous[position - 1] + (expected != actual)))
        previous = row
    return previous[-1]


def summarize(rows: list[dict]) -> dict:
    successful = [row for row in rows if "word_errors" in row]
    if not successful:
        return {"clips": len(rows), "failed": len(rows)}
    timing = sorted(row["stt_ms"] for row in successful)
    total_words = sum(row["reference_words"] for row in successful)
    return {
        "clips": len(rows), "failed": len(rows) - len(successful),
        "reference_words": total_words,
        "wer_percent": round(100 * sum(row["word_errors"] for row in successful) / total_words, 2),
        "stt_p50_ms": round(median(timing)),
        "stt_p95_ms": timing[math.ceil(len(timing) * 0.95) - 1],
        "flagged_for_review": sum(row["needs_review"] for row in successful),
    }


async def benchmark(manifest: Path) -> dict:
    settings = get_settings()
    if not settings.groq_api_key or not settings.groq_api_key.get_secret_value().strip():
        raise SystemExit("Set GROQ_API_KEY in backend/.env or the environment.")
    output = {model: [] for model in MODELS}
    async with httpx.AsyncClient() as client:
        providers = {
            model: GroqTranscriptionProvider(settings.model_copy(update={
                "groq_transcription_enabled": True, "groq_transcription_model": model,
            }), client)
            for model in MODELS
        }
        for index, entry in enumerate(json.loads(manifest.read_text())):
            path = manifest.parent / entry["path"]
            language = entry.get("language", "en")
            expected = words(entry["reference"])
            if not expected:
                raise SystemExit(f"A nonempty reference is required for {path.name}.")
            started = perf_counter()
            pcm = await asyncio.to_thread(decode_recording, path.read_bytes(), FORMATS[path.suffix.lower()])
            decode_ms = round((perf_counter() - started) * 1000)
            prompt = transcription_prompt(language, tuple(entry.get("context", [])))
            # Alternate request order to reduce a consistent connection warm-up advantage.
            for model in (MODELS if index % 2 == 0 else reversed(MODELS)):
                row = {
                    "clip": path.name, "category": entry.get("category", language),
                    "audio_seconds": round(len(pcm) / (2 * SAMPLE_RATE), 2), "decode_ms": decode_ms,
                }
                started = perf_counter()
                try:
                    result = await providers[model].transcribe_pcm(pcm, language, prompt=prompt)
                    row.update(word_errors=word_errors(expected, words(result.text)), reference_words=len(expected),
                               needs_review=result.needs_review)
                except WhisperUnavailable as error:
                    row.update(error=error.category, upstream_status=error.status)
                except InvalidVoiceAudio as error:
                    row.update(error=type(error).__name__)
                row["stt_ms"] = round((perf_counter() - started) * 1000)
                output[model].append(row)
    paired_indices = [
        index for index, rows in enumerate(zip(*output.values())) if all("word_errors" in row for row in rows)
    ]
    return {
        model: {
            "overall": summarize(rows),
            "categories": {
                name: summarize([row for row in rows if row["category"] == name])
                for name in sorted({row["category"] for row in rows})
            },
            "paired_categories": {
                name: summarize([rows[index] for index in paired_indices if rows[index]["category"] == name])
                for name in sorted({row["category"] for row in rows})
            },
            "clips": rows,
        }
        for model, rows in output.items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    print(json.dumps(asyncio.run(benchmark(parser.parse_args().manifest)), indent=2))
