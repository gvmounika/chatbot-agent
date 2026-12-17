"""Text helpers shared by the voice front ends.

The chat service was written for a screen: bullet lists, "Rs 1080.00", "Reply YES to confirm".
These helpers adapt text in both directions without touching the chat service:

  to_speech()            bot reply   -> something that sounds natural when read aloud
  normalize_spoken_reply  caller text -> "yes" / "no" while an order is waiting for confirmation
"""

from __future__ import annotations

import re
import unicodedata

# Spoken ways of saying yes / no in English and Indian languages. Speech-to-text may return them
# in Latin script ("haan ji") or native script ("हाँ जी"), so both are listed.
SPOKEN_YES = {
    "yes", "yeah", "yep", "y", "ok", "okay", "sure", "confirm", "confirmed", "done", "correct",
    "haan", "han", "ha", "haa", "haanji", "ji", "jee", "theek", "thik", "bilkul", "karo", "kar", "bhejo", "chalega",
    "avunu", "sari", "sare", "cheyandi", "pampandi", "aam", "houdu",
    "हाँ", "हां", "हा", "जी", "ठीक", "बिल्कुल", "करो", "भेजो",
    "అవును", "సరే", "సరి", "ఓకే", "పంపండి",
    "ஆம்", "சரி", "ಹೌದು", "ಸರಿ", "അതെ", "ശരി", "হ্যাঁ", "হ্যা", "ঠিক", "હા", "ਹਾਂ", "ਹਾਂਜੀ", "ହଁ",
}
SPOKEN_NO = {
    "no", "nope", "cancel", "stop", "dont", "don't", "wait",
    "nahi", "nahin", "mat", "ruko", "rehne", "vaddu", "ledu", "aagu", "aapandi", "venda", "illai", "beda",
    "नहीं", "नही", "मत", "रुको", "रहने",
    "వద్దు", "లేదు", "ఆపండి",
    "வேண்டாம்", "இல்லை", "ಬೇಡ", "ಇಲ್ಲ", "വേണ്ട", "ഇല്ല", "না", "ના", "ਨਹੀਂ", "ਨਹੀ", "ନା", "ନାହିଁ",
}
# A short answer is a confirmation; a long sentence is probably a new request or a change.
_MAX_CONFIRM_WORDS = 4


def _words(text: str) -> list[str]:
    # Drop punctuation and symbols only. Indic vowel signs are combining marks, which a plain
    # [^\w] regex would strip, breaking words such as "हाँ".
    kept = "".join(" " if unicodedata.category(c)[0] in "PS" and c != "'" else c for c in text.lower())
    return kept.split()


def normalize_spoken_reply(text: str, awaiting_confirmation: bool) -> str:
    """Return "yes"/"no" for a short spoken confirmation, otherwise the text unchanged.

    Only applied while an order is waiting, so "ok, 10 curd also" is never mistaken for a yes
    outside a confirmation, and longer sentences are passed through for the agent to read.
    """
    if not awaiting_confirmation:
        return text
    words = _words(text)
    if not words or len(words) > _MAX_CONFIRM_WORDS:
        return text
    has_no = any(w in SPOKEN_NO for w in words)
    has_yes = any(w in SPOKEN_YES for w in words)
    if has_no:  # "no", "nahi bhai", "haan nahi" -> no (cancel wins when in doubt)
        return "no"
    if has_yes:
        return "yes"
    return text


_RUPEES = re.compile(r"Rs\.?\s*(\d+)(?:\.(\d{2}))?")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.MULTILINE)
_TIMES = re.compile(r"(\d+)\s*x\s+", re.IGNORECASE)


def _rupees(m: re.Match) -> str:
    whole, paise = m.group(1), m.group(2)
    return f"{whole} rupees" if not paise or paise == "00" else f"{whole} rupees {int(paise)} paise"


def to_speech(reply: str) -> str:
    """Turn a chat reply into plain sentences for text-to-speech."""
    text = reply.replace("Reply YES to confirm or NO to cancel.", "Shall I place it? Please say yes or no.")
    text = re.sub(r"[*_`#>]+", "", text)                         # markdown
    text = _BULLET.sub("", text)                                   # list markers
    text = _RUPEES.sub(_rupees, text)                              # Rs 1080.00 -> 1080 rupees
    text = _TIMES.sub(r"\1 ", text)                                # 20 x Milk -> 20 Milk
    text = re.sub(r"\s*=\s*", ", ", text)                          # "Milk = 1080 rupees"
    text = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", r"\3/\2/\1", text)  # ISO date -> 04/12/2026
    lines = [ln.strip().rstrip(":").rstrip(".") for ln in text.splitlines() if ln.strip()]
    text = ""
    for ln in lines:  # one sentence per line; "?", "!" and the Hindi full stop "।" already end one
        text += ln if not text else (" " if text.endswith(_ENDS) else ". ") + ln
    return re.sub(r"\s{2,}", " ", text).strip() + ("." if text and not text.endswith(_ENDS) else "")


_ENDS = ("?", "!", ".", "।")
