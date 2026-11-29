"""Patient speech synthesis: OpenAI TTS by default, ElevenLabs as an alternative provider."""

from __future__ import annotations

import logging
import os
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from openai import APIError, AsyncOpenAI

from vip import game
from vip.patient.voice import turn_delivery

logger = logging.getLogger(__name__)

VOICE_STYLE_INSTRUCTIONS = {
    "calm": "Speak calmly and naturally, with an even pace.",
    "hesitant": "Speak naturally with mild hesitation and a few thoughtful pauses.",
    "worried": "Sound concerned and slightly worried, without becoming dramatic.",
    "frustrated": "Sound mildly frustrated, while remaining conversational.",
    "soft": "Speak softly and gently, with a measured pace.",
    "matter_of_fact": "Speak plainly and matter-of-factly at a natural pace.",
    "warm": "Sound warm and open, with a natural conversational pace.",
    "upbeat": "Sound lightly upbeat, without exaggerating the emotion.",
}
ELEVENLABS_STABILITY_BY_STYLE = {
    "calm": 0.7,
    "hesitant": 0.48,
    "worried": 0.32,
    "frustrated": 0.35,
    "soft": 0.72,
    "matter_of_fact": 0.78,
    "warm": 0.56,
    "upbeat": 0.42,
}
ELEVENLABS_STYLE_BY_ARCHETYPE = {
    "anxious": 0.3,
    "chatty": 0.38,
    "downplayer": 0.14,
    "stoic": 0.08,
    "irritable": 0.34,
    "embarrassed": 0.18,
    "researcher": 0.12,
}
ELEVENLABS_STYLE_BY_RESPONSE = {
    "calm": 0.08,
    "hesitant": 0.2,
    "worried": 0.3,
    "frustrated": 0.34,
    "soft": 0.08,
    "matter_of_fact": 0.05,
    "warm": 0.2,
    "upbeat": 0.28,
}


def default_voice() -> str:
    return os.getenv("OPENAI_TTS_VOICE", "marin")


def speech_instructions(patient_response: dict, session: game.GameSession | None) -> str:
    instructions = (
        f"Convey a {patient_response['emotion']} emotion. "
        f"{VOICE_STYLE_INSTRUCTIONS[patient_response['voice_style']]}"
    )
    if session is not None:
        voice = session.persona.get("voice") or {}
        persona_delivery = " ".join([*voice.get("delivery", []), *voice.get("presentation", [])])
        instructions += (
            f" Voice of this patient: {persona_delivery}"
            f" Right now: {turn_delivery(session.state.mood_text())}."
        )
    return instructions


def elevenlabs_voice_id(session: game.GameSession | None) -> str:
    if session is not None:
        persona = session.persona
        sex = persona.get("sex")
        age = persona.get("age")
        if sex in {"M", "F"} and isinstance(age, int) and not isinstance(age, bool):
            age_band = "OLDER" if age >= 55 else "YOUNGER"
            voice_id = os.getenv(f"ELEVENLABS_VOICE_ID_{sex}_{age_band}", "").strip()
            if voice_id:
                return voice_id
    return os.getenv("ELEVENLABS_VOICE_ID", "").strip()


def elevenlabs_voice_settings(
    patient_response: dict,
    session: game.GameSession | None,
) -> dict[str, float | bool]:
    voice_style = patient_response["voice_style"]
    persona = session.persona if session is not None else {}
    archetype = persona.get("archetype")
    persona_voice = persona.get("voice") or {}
    rate = persona_voice.get("rate", 1.0)
    speed = (
        min(max(float(rate), 0.7), 1.2)
        if isinstance(rate, (int, float)) and not isinstance(rate, bool)
        else 1.0
    )
    return {
        "stability": ELEVENLABS_STABILITY_BY_STYLE[voice_style],
        "similarity_boost": 0.75,
        "style": max(
            ELEVENLABS_STYLE_BY_ARCHETYPE.get(archetype, 0.0),
            ELEVENLABS_STYLE_BY_RESPONSE[voice_style],
        ),
        "use_speaker_boost": True,
        "speed": speed,
    }


# Eleven v3/v4 act out a leading [tag] instead of reading it. The tag comes from the reply's emotion
# (which follows the mood engine, see SessionState.tune_delivery); a neutral reply uses its voice
# style, and a plain calm one gets no tag. Only the voice gets it: the transcript stays clean.
ELEVENLABS_TAG_MODELS = ("eleven_v3", "eleven_v4")
ELEVENLABS_EMOTION_TAGS = {
    "anxious": "nervously", "concerned": "worried", "irritated": "annoyed", "sad": "sadly",
    "relieved": "relieved", "curious": "curious", "reassured": "reassured",
}
ELEVENLABS_STYLE_TAGS = {
    "hesitant": "hesitantly", "worried": "worried", "frustrated": "frustrated", "soft": "softly",
    "warm": "warmly", "upbeat": "cheerfully",
}


def elevenlabs_text(patient_response: dict, model_id: str) -> str:
    text = patient_response["text"]
    if not model_id.startswith(ELEVENLABS_TAG_MODELS):
        return text
    tag = (ELEVENLABS_EMOTION_TAGS.get(patient_response.get("emotion"))
           or ELEVENLABS_STYLE_TAGS.get(patient_response.get("voice_style")))
    return f"[{tag}] {text}" if tag else text


async def synthesize_with_elevenlabs(
    patient_response: dict,
    session: game.GameSession | None,
) -> tuple[bytes, str]:
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set ELEVENLABS_API_KEY in the server environment",
        )
    voice_id = elevenlabs_voice_id(session)
    if not voice_id:
        raise HTTPException(
            status_code=503,
            detail="Set an ElevenLabs voice ID for this patient or ELEVENLABS_VOICE_ID",
        )

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}"
    model_id = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_v4_turbo")
    payload = {
        "text": elevenlabs_text(patient_response, model_id),
        "model_id": model_id,
        "voice_settings": elevenlabs_voice_settings(patient_response, session),
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as http_client:
            response = await http_client.post(
                url,
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": api_key},
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        status_code = error.response.status_code
        logger.warning("ElevenLabs speech synthesis failed with HTTP %s", status_code)
        raise HTTPException(
            status_code=502,
            detail=f"ElevenLabs patient speech failed (HTTP {status_code})",
        ) from error
    except httpx.RequestError as error:
        logger.exception("Could not reach ElevenLabs for patient speech")
        raise HTTPException(
            status_code=502,
            detail="Unable to reach ElevenLabs for patient speech",
        ) from error

    if not response.content:
        logger.error("ElevenLabs returned an empty patient speech response")
        raise HTTPException(status_code=502, detail="ElevenLabs returned empty patient audio")
    return response.content, voice_id


async def synthesize_patient_response(
    client: AsyncOpenAI,
    patient_response: dict,
    session: game.GameSession | None = None,
) -> tuple[bytes, str]:
    """Returns (mp3 bytes, voice used). Game patients use their own voice, falling back to the default."""
    provider = os.getenv("TTS_PROVIDER", "openai").strip().lower()
    if provider == "elevenlabs":
        return await synthesize_with_elevenlabs(patient_response, session)
    if provider != "openai":
        raise HTTPException(status_code=500, detail="TTS_PROVIDER must be 'openai' or 'elevenlabs'")

    persona_voice = ((session.persona.get("voice") or {}).get("tts_voice") if session else None)
    voices = [v for v in (persona_voice, default_voice()) if v]
    voices = list(dict.fromkeys(voices))
    last_error: APIError | None = None
    for voice in voices:
        try:
            audio_response = await client.audio.speech.create(
                model=os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
                voice=voice,
                input=patient_response["text"],
                instructions=speech_instructions(patient_response, session),
                response_format="mp3",
            )
            return audio_response.content, voice
        except APIError as error:
            last_error = error
            logger.warning("OpenAI speech synthesis failed with voice %s", voice)
    logger.error("OpenAI patient speech synthesis failed")
    raise HTTPException(
        status_code=502,
        detail=f"OpenAI patient speech failed (HTTP {getattr(last_error, 'status_code', None) or 502})",
    ) from last_error
