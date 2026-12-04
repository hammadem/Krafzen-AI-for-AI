from unittest.mock import AsyncMock, Mock, patch
import io
import wave

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def wav():
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b'\x00\x00' * 12000)
    return out.getvalue()


def test_transcribe_audio_success():
    service = AsyncMock()
    service.is_configured = Mock(return_value=True)
    service.transcribe_file.return_value = ("draw a wall", "en", 1.5)

    with patch("app.api.transcriber.gemini_transcription_service", service):
        response = client.post(
            "/api/v1/transcribe",
            files={"file": ("command.wav", wav(), "audio/wav")},
        )

    assert response.status_code == 200
    assert response.json()["text"] == "draw a wall"


def test_transcribe_audio_validation_error():
    service = AsyncMock()
    service.is_configured = Mock(return_value=True)
    service.transcribe_file.side_effect = ValueError("invalid audio")

    with patch("app.api.transcriber.gemini_transcription_service", service):
        response = client.post(
            "/api/v1/transcribe",
            files={"file": ("command.wav", b"audio", "audio/wav")},
        )

    assert response.status_code == 422


def test_transcribe_url_is_explicitly_disabled():
    response = client.post(
        "/api/v1/transcribe-url",
        params={"audio_url": "https://example.com/audio.wav"},
    )

    assert response.status_code == 501


def test_invalid_wav_never_calls_provider():
    service = AsyncMock()
    service.is_configured = Mock(return_value=True)
    with patch("app.api.transcriber.gemini_transcription_service", service):
        response = client.post("/api/v1/transcribe", files={"file": ("invalid.wav", b"audio", "audio/wav")})
    assert response.status_code == 422
    service.transcribe_file.assert_not_awaited()

def test_disabled_voice_provider_is_fail_closed():
    service = AsyncMock()
    service.is_configured = Mock(return_value=False)
    with patch("app.api.transcriber.gemini_transcription_service", service):
        response = client.post("/api/v1/transcribe", files={"file": ("command.wav", wav(), "audio/wav")})
    assert response.status_code == 503
    service.transcribe_file.assert_not_awaited()
