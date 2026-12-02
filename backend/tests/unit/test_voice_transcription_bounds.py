import io
import wave
from unittest.mock import AsyncMock, patch
import pytest
from app.services.gemini_transcription_service import GeminiTranscriptionService, validate_pcm_wav

def wav(seconds=1):
    out=io.BytesIO()
    with wave.open(out,"wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000)
        f.writeframes(b"\x00\x00"*8000*seconds)
    return out.getvalue()

def test_real_pcm_wav_and_bounds():
    assert validate_pcm_wav(wav())==1
    for invalid in (b"not audio",wav()[:-1],wav(61)):
        with pytest.raises(ValueError):
            validate_pcm_wav(invalid)

@pytest.mark.asyncio
async def test_provider_contract_is_inline_and_does_not_execute_transcript():
    mock=AsyncMock(return_value={"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"Draw a 4 m by 3 m room"}]}}]})
    with patch.object(GeminiTranscriptionService,"is_configured",return_value=True), patch("app.services.gemini_transcription_service._generate_content",mock):
        text,language,duration=await GeminiTranscriptionService().transcribe_file(wav(),"test.wav")
    assert text=="Draw a 4 m by 3 m room" and language is None and duration==1
    assert mock.call_args.args[1][1]["inlineData"]["mimeType"]=="audio/wav"
    mock.assert_awaited_once()
