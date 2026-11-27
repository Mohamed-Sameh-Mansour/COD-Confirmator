"""
Audio Validator & Sanitizer for Voice Notes before sending to Groq Whisper-Large-V3.
"""
from pathlib import Path
from typing import Set
from app.core.exceptions import AudioTranscriptionError


class AudioValidator:
    """Validates audio format, size (max 25MB for Groq Free Tier), and non-empty payload."""

    SUPPORTED_EXTENSIONS: Set[str] = {".ogg", ".mp3", ".wav", ".m4a", ".webm", ".flac", ".mp4"}
    MAX_FILE_SIZE_BYTES: int = 25 * 1024 * 1024  # 25 MB Groq Whisper limit
    MIN_FILE_SIZE_BYTES: int = 16  # Minimum valid header bytes

    @classmethod
    def validate_audio(cls, audio_bytes: bytes, filename: str = "voice_note.ogg") -> str:
        if not isinstance(audio_bytes, (bytes, bytearray)) or len(audio_bytes) < cls.MIN_FILE_SIZE_BYTES:
            raise AudioTranscriptionError(
                f"Audio payload is empty or too small ({len(audio_bytes) if audio_bytes else 0} bytes)."
            )
        if len(audio_bytes) > cls.MAX_FILE_SIZE_BYTES:
            raise AudioTranscriptionError(
                f"Audio payload exceeds Groq 25MB free-tier limit ({len(audio_bytes)} bytes)."
            )
        ext = Path(filename).suffix.lower()
        if ext not in cls.SUPPORTED_EXTENSIONS:
            raise AudioTranscriptionError(
                f"Unsupported audio format '{ext}'. Supported: {sorted(cls.SUPPORTED_EXTENSIONS)}"
            )
        return ext
