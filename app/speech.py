"""Microphone input and spoken replies for the web chat page, with a choice of speech provider.

    GET  /speech/status                                   {"enabled", "stt": [...], "tts": [...]}
    POST /speech/transcribe?provider=sarvam|deepgram|elevenlabs   body: WAV -> {"heard", "message", "language", "provider"}
    POST /speech/speak  {"text", "provider": "sarvam"|"elevenlabs"|"deepgram"}   -> MP3 of the reply

A provider is offered only when its key is in .env, so the page lists what can actually be tested:
    listen (STT):  sarvam (SARVAM_API_KEY)  deepgram (DEEPGRAM_API_KEY, no Telugu)
                   elevenlabs Scribe (ELEVENLABS_API_KEY; the key needs the speech_to_text permission)
    speak  (TTS):  sarvam (SARVAM_API_KEY)  elevenlabs (ELEVENLABS_API_KEY)
                   deepgram Aura (DEEPGRAM_API_KEY; English voices only, Hindi is read with an English accent)

The page records, gets the text back, then sends it through the normal POST /chat, so a spoken
message goes through exactly the same agent, tools and YES/NO confirmation as a typed one.
"""

from __future__ import annotations

import base64
import logging
import os
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from voice.speech_text import normalize_spoken_reply, to_speech

from .confirm_text import script_language

log = logging.getLogger("chatbot.speech")
router = APIRouter(prefix="/speech", tags=["speech"])

MAX_AUDIO_BYTES = 5 * 1024 * 1024  # ~2.5 minutes of 16 kHz mono WAV; the page stops at 10 s
MAX_SPEAK_CHARS = 1500
STT_KEYS = {"sarvam": "SARVAM_API_KEY", "deepgram": "DEEPGRAM_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
TTS_KEYS = {"sarvam": "SARVAM_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY", "deepgram": "DEEPGRAM_API_KEY"}
ELEVEN_VOICE = "hpp4J3VqNfWAUOO0d1Us"  # stock voice, same default as the voice prototypes


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _available(keys: dict[str, str]) -> list[str]:
    return [name for name, key in keys.items() if _env(key)]


def _key_for(provider: str, keys: dict[str, str]) -> str:
    if provider not in keys:
        raise HTTPException(400, f"Unknown provider {provider!r}; choose one of {', '.join(keys)}")
    key = _env(keys[provider])
    if not key:
        raise HTTPException(503, f"{provider} needs {keys[provider]} in .env")
    return key


class Transcript(BaseModel):
    heard: str  # what the speech service heard
    message: str  # what to send to /chat ("haan ji" becomes "yes" while an order awaits confirmation)
    language: str | None = None
    provider: str


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    provider: str = "sarvam"


def reply_language(text: str) -> str:
    """Voice for the reply, from the script it is written in (te-IN, ta-IN, hi-IN...); Latin -> en-IN."""
    return f"{script_language(text)}-IN"


@router.get("/status")
async def status() -> dict[str, Any]:
    stt, tts = _available(STT_KEYS), _available(TTS_KEYS)
    return {"enabled": bool(stt), "stt": stt, "tts": tts}


# ---------- listening ----------

async def _sarvam_stt(http: httpx.AsyncClient, key: str, audio: bytes, mime: str) -> tuple[str, str | None]:
    data = {
        "model": _env("VOICE_STT_MODEL", "saaras:v4"),
        "language_code": "unknown",  # auto-detect Hindi / Telugu / English per recording
        # codemix keeps Hindi/Telugu words in their own script and English words in English, so the
        # agent can tell which language was spoken and answer in it (translit would romanise everything).
        "mode": _env("VOICE_WEB_STT_MODE", "codemix"),
    }
    res = await http.post("https://api.sarvam.ai/speech-to-text", headers={"api-subscription-key": key},
                          data=data, files={"file": ("speech.wav", audio, mime)})
    _check(res, "Sarvam STT")
    body = res.json()
    return body.get("transcript") or "", body.get("language_code")


async def _deepgram_stt(http: httpx.AsyncClient, key: str, audio: bytes, mime: str) -> tuple[str, str | None]:
    # nova-3 "multi" = multilingual mode for Hindi-English code-switching. No Telugu.
    res = await http.post("https://api.deepgram.com/v1/listen",
                          params={"model": "nova-3", "language": "multi", "smart_format": "true"},
                          headers={"Authorization": f"Token {key}", "Content-Type": mime}, content=audio)
    _check(res, "Deepgram STT")
    alt = res.json()["results"]["channels"][0]["alternatives"][0]
    return alt.get("transcript") or "", (alt.get("languages") or [None])[0]


async def _elevenlabs_stt(http: httpx.AsyncClient, key: str, audio: bytes, mime: str) -> tuple[str, str | None]:
    # Scribe auto-detects the language (Hindi and Telugu included).
    res = await http.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": key},
                          data={"model_id": _env("ELEVENLABS_STT_MODEL", "scribe_v1")},
                          files={"file": ("speech.wav", audio, mime)})
    _check(res, "ElevenLabs Scribe")
    body = res.json()
    return body.get("text") or "", body.get("language_code")


STT = {"sarvam": _sarvam_stt, "deepgram": _deepgram_stt, "elevenlabs": _elevenlabs_stt}


@router.post("/transcribe", response_model=Transcript)
async def transcribe(request: Request, awaiting: bool = False, provider: str = "sarvam") -> Transcript:
    key = _key_for(provider, STT_KEYS)
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "No audio received")
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Recording too long")
    async with httpx.AsyncClient(timeout=30) as http:
        heard, language = await STT[provider](http, key, audio, request.headers.get("content-type", "audio/wav"))
    heard = heard.strip()
    # Silence or noise comes back as a stray letter ("A.") in a random language: don't send that to the agent.
    message = normalize_spoken_reply(heard, awaiting) if sum(ch.isalpha() for ch in heard) >= 2 else ""
    log.info("%s heard=%r -> message=%r language=%s", provider, heard, message, language)
    return Transcript(heard=heard, message=message, language=language, provider=provider)


# ---------- speaking ----------

async def _sarvam_tts(http: httpx.AsyncClient, key: str, text: str, language: str) -> bytes:
    res = await http.post("https://api.sarvam.ai/text-to-speech", headers={"api-subscription-key": key}, json={
        "text": text,
        "target_language_code": language,
        "model": _env("VOICE_TTS_MODEL", "bulbul:v3"),
        "speaker": _env("VOICE_TTS_VOICE", "shubh"),
        "speech_sample_rate": 22050,
        "output_audio_codec": "mp3",
    })
    _check(res, "Sarvam TTS")
    audios = res.json().get("audios") or []
    if not audios:
        raise HTTPException(502, "Speech service returned no audio")
    return b"".join(base64.b64decode(a) for a in audios)


async def _elevenlabs_tts(http: httpx.AsyncClient, key: str, text: str, language: str) -> bytes:
    # Flash v2.5 is fastest and speaks Hindi, English and Tamil; other Indian languages need eleven_v3 (slower).
    lang = language.split("-")[0]
    model = _env("ELEVENLABS_MODEL", "eleven_flash_v2_5") if lang in ("hi", "en", "ta") else "eleven_v3"
    voice = _env("ELEVENLABS_VOICE_ID", ELEVEN_VOICE)
    res = await http.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                          params={"output_format": "mp3_44100_128"}, headers={"xi-api-key": key},
                          json={"text": text, "model_id": model, "language_code": lang})
    _check(res, "ElevenLabs TTS")
    return res.content


async def _deepgram_tts(http: httpx.AsyncClient, key: str, text: str, language: str) -> bytes:
    # Aura has no Hindi or Telugu voices: every reply uses the English voice (demo only).
    res = await http.post("https://api.deepgram.com/v1/speak",
                          params={"model": _env("DEEPGRAM_TTS_MODEL", "aura-2-thalia-en"), "encoding": "mp3"},
                          headers={"Authorization": f"Token {key}"}, json={"text": text})
    _check(res, "Deepgram Aura")
    return res.content


TTS = {"sarvam": _sarvam_tts, "elevenlabs": _elevenlabs_tts, "deepgram": _deepgram_tts}


@router.post("/speak")
async def speak(req: SpeakRequest) -> Response:
    key = _key_for(req.provider, TTS_KEYS)
    text = to_speech(req.text)[:MAX_SPEAK_CHARS]
    async with httpx.AsyncClient(timeout=60) as http:
        audio = await TTS[req.provider](http, key, text, reply_language(text))
    return Response(audio, media_type="audio/mpeg")


def _check(res: httpx.Response, what: str) -> None:
    if res.status_code != 200:
        log.error("%s %s: %s", what, res.status_code, res.text[:500])
        raise HTTPException(502, f"{what} failed ({res.status_code}){_reason(res)}")


def _reason(res: httpx.Response) -> str:
    """The provider's own one-line reason (e.g. a key without permission), when it gives one."""
    try:
        detail = res.json().get("detail") or res.json().get("err_msg") or res.json().get("message")
    except ValueError:
        return ""
    if isinstance(detail, dict):
        detail = detail.get("message")
    return f": {str(detail)[:200]}" if detail else ""
