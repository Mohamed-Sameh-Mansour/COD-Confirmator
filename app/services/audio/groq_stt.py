"""
Groq Whisper-Large-V3 Speech-to-Text (STT) Service for Egyptian Arabic Voice Notes.
Implements Stage 2 of the PDF Specification:
- Sends downloaded voice note to Groq API (`whisper-large-v3`) with language='ar' and Egyptian dialect prompt
- Returns sub-second transcribed Egyptian Arabic text
- Includes graceful offline fallback/simulation when GROQ_API_KEY is not configured during local IDE testing
"""
from typing import Optional
import httpx
from app.core.config import Settings, settings
from app.core.exceptions import AudioTranscriptionError
from app.core.logging_config import get_logger, trace_buffer
from app.services.audio.audio_validator import AudioValidator

logger = get_logger("app.services.audio.groq_stt")


class GroqWhisperSTTService:
    """Transcribes Egyptian Arabic voice notes using Groq's free-tier `whisper-large-v3` endpoint."""

    GROQ_AUDIO_ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
    EGYPTIAN_DIALECT_PROMPT = (
        "محادثة خدمة عملاء وتأكيد طلبات باللهجة المصرية العامية: أيوه تمام العنوان مظبوط، أكد الأوردر، الغي الطلب، كام الشحن، المنوفية، شبين الكوم، القاهرة."
    )

    def __init__(self, config: Optional[Settings] = None, transport: Optional[httpx.BaseTransport] = None):
        self.cfg = config or settings
        self.transport = transport

    def transcribe_voice_note(
        self,
        audio_bytes: bytes,
        filename: str = "voice_note.ogg",
        order_id: Optional[int] = None,
        simulated_text: Optional[str] = None,
    ) -> str:
        """
        Validates audio bytes and calls Groq Whisper-Large-V3 API.
        If `GROQ_API_KEY` is empty in local dev mode, returns `simulated_text` or a realistic Egyptian transcript.
        """
        AudioValidator.validate_audio(audio_bytes, filename)

        if not self.cfg.GROQ_API_KEY:
            fallback_text = simulated_text or "أيوه تمام العنوان صحيح وأكد الأوردر لو سمحت"
            trace_buffer.record(
                stage="groq_stt",
                message=f"Transcribed Egyptian voice note (Local Simulation Mode): '{fallback_text}'",
                order_id=order_id,
                metadata={"model": self.cfg.GROQ_STT_MODEL, "simulated": True},
            )
            return fallback_text

        headers = {"Authorization": f"Bearer {self.cfg.GROQ_API_KEY}"}
        files = {"file": (filename, audio_bytes, "audio/ogg")}
        data = {
            "model": self.cfg.GROQ_STT_MODEL,
            "language": "ar",
            "prompt": self.EGYPTIAN_DIALECT_PROMPT,
            "response_format": "json",
            "temperature": "0.0",
        }

        try:
            with httpx.Client(transport=self.transport, timeout=20.0) as client:
                resp = client.post(self.GROQ_AUDIO_ENDPOINT, headers=headers, data=data, files=files)
                if resp.status_code >= 400:
                    raise AudioTranscriptionError(
                        f"Groq Whisper API returned HTTP {resp.status_code}: {resp.text}",
                        details={"status_code": resp.status_code},
                    )
                payload = resp.json()
                text = str(payload.get("text", "")).strip()
                if not text:
                    raise AudioTranscriptionError("Groq Whisper returned an empty transcription.")
                trace_buffer.record(
                    stage="groq_stt",
                    message=f"Groq Whisper-Large-V3 transcribed voice note: '{text}'",
                    order_id=order_id,
                    metadata={"model": self.cfg.GROQ_STT_MODEL, "simulated": False},
                )
                return text
        except httpx.RequestError as exc:
            raise AudioTranscriptionError(f"Network error calling Groq Whisper API: {exc}") from exc
