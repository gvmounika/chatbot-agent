"""Pick the speech-to-text and text-to-speech provider from .env, so they can be compared.

    VOICE_STT = google | sarvam | azure | deepgram      (default google)
    VOICE_TTS = google | sarvam | azure | elevenlabs    (default google)

Listening and speaking are chosen separately, so any mix works (e.g. Deepgram ears, Azure voice).
Each provider needs its own key; a missing key fails at start-up with the variable to set.

Shared settings:
    VOICE_LANGUAGE        language to speak, and to listen in when only one is allowed (default hi-IN)
    VOICE_STT_LANGUAGES   candidates for providers that auto-detect (default hi-IN,en-IN,te-IN)
    VOICE_STT_MODEL / VOICE_TTS_MODEL / VOICE_TTS_VOICE   optional overrides of the defaults below
"""

from __future__ import annotations

import os

from livekit.agents import stt as lk_stt
from livekit.agents import tts as lk_tts

STT_PROVIDERS = ("google", "sarvam", "azure", "deepgram")
TTS_PROVIDERS = ("google", "sarvam", "azure", "elevenlabs")

# Azure neural voices per language (female voices; set VOICE_TTS_VOICE for others).
# ElevenLabs stock voice (LiveKit's default); pick any voice id from the ElevenLabs library.
_ELEVEN_VOICE = "hpp4J3VqNfWAUOO0d1Us"
_AZURE_VOICES = {"hi-IN": "hi-IN-SwaraNeural", "te-IN": "te-IN-ShrutiNeural", "en-IN": "en-IN-NeerjaNeural"}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name, "").strip()
    return value or default


def _require(*names: str) -> None:
    missing = [n for n in names if not _env(n)]
    if missing:
        raise RuntimeError(f"Voice provider needs {', '.join(missing)} in .env")


def _google_credentials() -> str:
    _require("GOOGLE_APPLICATION_CREDENTIALS")  # path to a service-account JSON key file
    path = _env("GOOGLE_APPLICATION_CREDENTIALS")
    if not os.path.isfile(path):
        raise RuntimeError(f"GOOGLE_APPLICATION_CREDENTIALS points to {path!r}, which does not exist")
    return path


def _languages() -> list[str]:
    return [lang.strip() for lang in (_env("VOICE_STT_LANGUAGES", "hi-IN,en-IN,te-IN") or "").split(",") if lang.strip()]


def build_stt(provider: str | None = None) -> lk_stt.STT:
    provider = (provider or _env("VOICE_STT", "google")).lower()
    model = _env("VOICE_STT_MODEL")

    if provider == "sarvam":
        from livekit.plugins import sarvam
        _require("SARVAM_API_KEY")
        return sarvam.STT(
            model=model or "saaras:v4",
            language="unknown",  # auto-detect per utterance
            # translit = Hindi/Telugu words in Latin script ("kal 20 packet bhejna");
            # codemix keeps native script; transcribe = plain transcription.
            mode=_env("VOICE_STT_MODE", "translit"),
        )
    if provider == "google":
        from livekit.plugins import google
        return google.STT(
            credentials_file=_google_credentials(),
            model=model or "chirp_3",
            languages=_languages(),
            detect_language=True,
            # Chirp models are regional; "us" is a multi-region endpoint that serves them.
            location=_env("GOOGLE_SPEECH_LOCATION", "us"),
        )
    if provider == "azure":
        from livekit.plugins import azure
        _require("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION")
        return azure.STT(language=_languages()[:4])  # Azure auto-detects among up to 4 languages
    if provider == "deepgram":
        from livekit.plugins import deepgram
        _require("DEEPGRAM_API_KEY")
        # language="multi" = Nova-3 multilingual mode, handles Hindi-English code-switching.
        # Telugu is not in Deepgram's multilingual set: prefer sarvam, google or azure for Telugu.
        return deepgram.STT(model=model or "nova-3", language="multi")
    raise ValueError(f"VOICE_STT={provider!r}; choose one of {', '.join(STT_PROVIDERS)}")


def build_tts(provider: str | None = None) -> lk_tts.TTS:
    provider = (provider or _env("VOICE_TTS", "google")).lower()
    language = _env("VOICE_LANGUAGE", "hi-IN")
    model, voice = _env("VOICE_TTS_MODEL"), _env("VOICE_TTS_VOICE")

    if provider == "sarvam":
        from livekit.plugins import sarvam
        _require("SARVAM_API_KEY")
        return sarvam.TTS(model=model or "bulbul:v3", target_language_code=language, speaker=voice or "shubh")
    if provider == "google":
        from livekit.plugins import google
        return google.TTS(credentials_file=_google_credentials(), language=language,
                          voice_name=voice or f"{language}-Chirp3-HD-Charon")
    if provider == "azure":
        from livekit.plugins import azure
        _require("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION")
        return azure.TTS(voice=voice or _AZURE_VOICES.get(language, "hi-IN-SwaraNeural"), language=language)
    if provider == "elevenlabs":
        from livekit.plugins import elevenlabs
        _require("ELEVENLABS_API_KEY")
        return elevenlabs.TTS(api_key=_env("ELEVENLABS_API_KEY"), model=model or "eleven_flash_v2_5",
                              voice_id=voice or _ELEVEN_VOICE, language=language.split("-")[0])
    raise ValueError(f"VOICE_TTS={provider!r}; choose one of {', '.join(TTS_PROVIDERS)}")
