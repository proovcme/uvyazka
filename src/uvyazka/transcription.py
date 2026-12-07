"""Optional local GigaAM transcription for meeting recordings."""
from __future__ import annotations

from importlib.metadata import version
import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .core import digest


MODEL = "v4_rnnt"


def _timestamp(seconds: float) -> str:
    whole_seconds, milliseconds = divmod(round(seconds * 1000), 1000)
    minutes, seconds = divmod(whole_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{milliseconds:03}"


def transcribe(recording: Path, output: Path, device: str) -> dict:
    recording = recording.expanduser().resolve(strict=True)
    output = output.expanduser().absolute()
    if not recording.is_file():
        raise ValueError("Укажите файл аудио или видео.")
    if output.suffix.lower() != ".txt" or not output.parent.is_dir():
        raise ValueError("Укажите новый TXT-файл в существующей папке.")
    if output.exists():
        raise ValueError("Файл стенограммы уже существует. Выберите другой путь.")
    ffmpeg = which("ffmpeg")
    if ffmpeg is None:
        raise ValueError("Для расшифровки нужен FFmpeg в PATH.")

    try:
        import gigaam
    except ImportError as exc:
        raise ValueError("Установите GigaAM v4 с поддержкой PyTorch. См. инструкцию приёма проекта.") from exc

    source_sha = digest(recording)
    try:
        with TemporaryDirectory(prefix="uvyazka-speech-") as temporary:
            wave = Path(temporary) / "audio.wav"
            decoded = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                                      "-i", str(recording), "-map", "0:a:0", "-ac", "1", "-ar", "16000", str(wave)],
                                     capture_output=True, check=False)
            if decoded.returncode:
                detail = decoded.stderr.decode(errors="replace").strip().splitlines()
                raise ValueError(detail[-1] if detail else "FFmpeg не смог прочитать звуковую дорожку.")
            engine = gigaam.load_model(MODEL, device=device)
            results = engine.transcribe_longform(str(wave), fr_batch_size=4)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f"GigaAM не смог расшифровать запись: {exc}") from exc
    if not isinstance(results, dict) or "e2e" not in results:
        raise ValueError("Нужна версия GigaAM v4 с результатом E2E.")

    lines = []
    for segment in results["e2e"].segments:
        text = " ".join(segment.text.split())
        if text:
            lines.append(f"[{_timestamp(segment.start)}–{_timestamp(segment.end)}] {text}")
    if not lines:
        raise ValueError("GigaAM не распознал речь в записи.")
    if digest(recording) != source_sha:
        raise ValueError("Запись изменилась во время распознавания. Повторите расшифровку.")

    engine_version = version("gigaam")
    header = [
        "Черновая машинная расшифровка",
        f"Запись: {recording.name}",
        f"SHA-256 записи: {source_sha}",
        f"Распознавание: GigaAM {engine_version}, {MODEL}, {device}",
        "Интервалы отсчитываются от начала записи.",
    ]
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, prefix=".speech-", delete=False) as file:
        temporary_output = Path(file.name)
    try:
        temporary_output.write_text("\n".join([*header, "", *lines, ""]), encoding="utf-8")
        os.link(temporary_output, output)
    finally:
        temporary_output.unlink(missing_ok=True)
    return {"transcript": str(output), "segments": len(lines), "source_sha256": source_sha}
