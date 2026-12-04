"""Authenticated voice-to-text; never executes CAD commands."""
import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from app.db.queries.project_queries import get_project
from app.db.supabase_client import db
from app.middlewares.auth import require_auth
from app.schemas.transcription import TranscriptionResponse
from app.services.gemini_transcription_service import gemini_transcription_service, MAX_AUDIO_BYTES, validate_pcm_wav

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe_audio(
    file: UploadFile = File(...),
    language: str | None = Query("en", max_length=12),
    session_id: UUID | None = Query(None),
    user: dict = Depends(require_auth),
):
    try:
        if session_id is not None:
            response = await run_in_threadpool(lambda: db.table("chat_sessions").select("project_id").eq("id",str(session_id)).eq("user_id",user["user_id"]).limit(1).execute())
            if not response or not response.data:
                raise HTTPException(status_code=404,detail="Chat session not found")
            pid=response.data[0].get("project_id")
            if pid:
                project=await get_project(str(pid),user)
                if not project:
                    raise HTTPException(status_code=404,detail="Project not found")
                if project.get("workspace_id"):
                    raise HTTPException(status_code=503,detail="Voice provider residency has not been verified for organization projects")
        if not gemini_transcription_service.is_configured():
            raise HTTPException(status_code=503,detail="Voice transcription provider is not enabled")
        if (file.content_type or "").split(";")[0].lower() not in ("audio/wav","audio/x-wav","audio/wave"):
            raise HTTPException(status_code=415,detail="Voice transcription requires PCM WAV audio")
        raw=await file.read(MAX_AUDIO_BYTES+1)
        if len(raw)>MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413,detail="Voice recording exceeds 8 MB")
        validate_pcm_wav(raw)
        text, _, duration = await asyncio.wait_for(gemini_transcription_service.transcribe_file(raw,"recording.wav",language),timeout=90)
        return TranscriptionResponse(status="success",text=text,language=language if language and language!="auto" else "unknown",filename="recording.wav",duration=duration,timestamp=datetime.now(UTC))
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422,detail="Invalid audio recording or language") from exc
    except Exception as exc:
        logger.warning("Voice transcription provider failed")
        raise HTTPException(status_code=503,detail="Voice transcription failed; use typed input or retry") from exc
    finally:
        await file.close()

@router.post("/transcribe-url", response_model=TranscriptionResponse, dependencies=[Depends(require_auth)])
async def transcribe_from_url(audio_url: str = Query(...), language: str | None = Query("en")):
    raise HTTPException(status_code=501,detail="Remote URL transcription is disabled")
