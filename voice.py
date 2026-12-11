"""Voice layer: speech-to-text (Groq Whisper, else local faster-whisper)
and text-to-speech (Google gTTS).
"""
import os
import re
import tempfile

import httpx

import config

TTS_LANGS = {"en", "ta", "hi", "te", "kn", "ml", "bn", "mr", "gu"}

_NAME_TO_CODE = {
    "english": "en",
    "tamil": "ta",
    "hindi": "hi",
    "telugu": "te",
    "kannada": "kn",
    "malayalam": "ml",
    "bengali": "bn",
    "marathi": "mr",
    "gujarati": "gu",
    "punjabi": "pa",
    "urdu": "ur",
}


def _normalise_lang(value: str | None) -> str:
    value = (value or "").lower().strip()
    code = _NAME_TO_CODE.get(value)
    if not code:
        code = value[:2] if value[:2] in _NAME_TO_CODE.values() else "en"
    # Whisper often labels Hindi speech as Urdu; treat it as Hindi so the
    # reply and the voice note come back in Hindi.
    return "hi" if code == "ur" else code


# --------------------------------------------------------------------------
# speech -> text
# --------------------------------------------------------------------------
def transcribe(path: str) -> tuple[str, str]:
    """Return (text, language_code)."""
    if config.GROQ_API_KEY:
        return _transcribe_groq(path)
    return _transcribe_local(path)


def _transcribe_groq(path: str) -> tuple[str, str]:
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {config.GROQ_API_KEY}"}

    # Groq validates the file extension, so make sure it is a supported one.
    ext = os.path.splitext(path)[1].lower()
    if ext not in {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".opus", ".wav", ".webm"}:
        ext = ".ogg"
    mime = {
        ".mp3": "audio/mpeg",
        ".mp4": "audio/mp4",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".webm": "audio/webm",
        ".flac": "audio/flac",
    }.get(ext, "audio/ogg")

    models = [config.GROQ_STT_MODEL]
    if config.GROQ_STT_MODEL != "whisper-large-v3":
        models.append("whisper-large-v3")

    last_error = "transcription failed"
    for model in models:
        with open(path, "rb") as audio:
            response = httpx.post(
                url,
                headers=headers,
                data={"model": model, "response_format": "verbose_json"},
                files={"file": (os.path.basename(path), audio, mime)},
                timeout=180,
            )
        if response.status_code == 200:
            data = response.json()
            return (data.get("text") or "").strip(), _normalise_lang(data.get("language"))

        last_error = f"{model}: {response.status_code} {response.text[:300]}"
        print(f"[stt] {last_error}")

    raise RuntimeError(last_error)


def _transcribe_local(path: str) -> tuple[str, str]:
    try:
        from faster_whisper import WhisperModel  # optional dependency
    except ImportError as exc:
        raise RuntimeError(
            "Voice transcription needs GROQ_API_KEY (free) or the optional "
            "faster-whisper package. See README."
        ) from exc

    model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
    segments, info = model.transcribe(path, vad_filter=True)
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return text, _normalise_lang(info.language)


# --------------------------------------------------------------------------
# text -> speech
# --------------------------------------------------------------------------
_EMOJI = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F1E6-\U0001F1FF" "\uFE0F" "\u200D" "]+"
)


def _clean_for_tts(text: str) -> str:
    text = _EMOJI.sub("", text)
    text = text.replace("₹", " rupees ").replace("·", ",").replace("—", ",")
    text = re.sub(r"[*_`#>~|]", "", text)
    text = re.sub(r"\n+", ". ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def speak(text: str, lang: str = "en") -> str:
    """Create an mp3 voice reply and return its path."""
    from gtts import gTTS  # imported lazily so text-only mode never fails

    lang = lang if lang in TTS_LANGS else "en"
    cleaned = _clean_for_tts(text)
    if not cleaned:
        raise ValueError("Nothing to speak")

    out = os.path.join(tempfile.gettempdir(), f"pg_reply_{os.getpid()}_{abs(hash(cleaned)) % 10**8}.mp3")
    try:
        gTTS(text=cleaned, lang=lang, slow=False).save(out)
    except Exception:
        # unsupported language -> speak in English instead of failing
        gTTS(text=cleaned, lang="en", slow=False).save(out)
    return out
