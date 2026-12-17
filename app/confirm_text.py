"""Order-confirmation text in the user's language, and the yes/no words accepted in reply.

The confirmation is built by code (exact OFBiz prices), not by the model, so its fixed wording is
translated here. The language is taken from the script of the user's message that started the order;
Latin script (English, Hinglish) gets English. "(YES)" / "(NO)" stay in every language so the English
words always work too. Translations: please have a native speaker review before production.
"""

from __future__ import annotations

# Unicode block of each Indian script -> language code.
SCRIPTS = (
    ("ఀ", "౿", "te"),  # Telugu
    ("஀", "௿", "ta"),  # Tamil
    ("ಀ", "೿", "kn"),  # Kannada
    ("ഀ", "ൿ", "ml"),  # Malayalam
    ("ঀ", "৿", "bn"),  # Bengali
    ("઀", "૿", "gu"),  # Gujarati
    ("਀", "੿", "pa"),  # Gurmukhi (Punjabi)
    ("଀", "୿", "od"),  # Odia
    ("ऀ", "ॿ", "hi"),  # Devanagari (Hindi; Marathi shares the script)
)

# language -> (header with {date}, total label, how to reply)
CONFIRM = {
    "en": ("Please confirm your order for {date}:", "Total", "Reply YES to confirm or NO to cancel."),
    "hi": ("{date} के लिए अपना ऑर्डर पक्का करें:", "कुल", "पक्का करने के लिए हाँ (YES), रद्द करने के लिए नहीं (NO) भेजें।"),
    "te": ("{date} కోసం మీ ఆర్డర్‌ను నిర్ధారించండి:", "మొత్తం",
           "నిర్ధారించడానికి అవును (YES), రద్దు చేయడానికి వద్దు (NO) అని పంపండి."),
    "ta": ("{date} க்கான உங்கள் ஆர்டரை உறுதிப்படுத்தவும்:", "மொத்தம்",
           "உறுதிப்படுத்த ஆம் (YES), ரத்து செய்ய வேண்டாம் (NO) என்று அனுப்புங்கள்."),
    "kn": ("{date} ರ ನಿಮ್ಮ ಆರ್ಡರ್ ಖಚಿತಪಡಿಸಿ:", "ಒಟ್ಟು", "ಖಚಿತಪಡಿಸಲು ಹೌದು (YES), ರದ್ದುಗೊಳಿಸಲು ಬೇಡ (NO) ಎಂದು ಕಳುಹಿಸಿ."),
    "ml": ("{date} നുള്ള നിങ്ങളുടെ ഓർഡർ സ്ഥിരീകരിക്കുക:", "ആകെ",
           "സ്ഥിരീകരിക്കാൻ അതെ (YES), റദ്ദാക്കാൻ വേണ്ട (NO) എന്ന് അയയ്ക്കുക."),
    "bn": ("{date} তারিখের জন্য আপনার অর্ডার নিশ্চিত করুন:", "মোট", "নিশ্চিত করতে হ্যাঁ (YES), বাতিল করতে না (NO) পাঠান।"),
    "gu": ("{date} માટે તમારો ઓર્ડર પુષ્ટિ કરો:", "કુલ", "પુષ્ટિ કરવા હા (YES), રદ કરવા ના (NO) મોકલો."),
    "pa": ("{date} ਲਈ ਆਪਣਾ ਆਰਡਰ ਪੱਕਾ ਕਰੋ:", "ਕੁੱਲ", "ਪੱਕਾ ਕਰਨ ਲਈ ਹਾਂ (YES), ਰੱਦ ਕਰਨ ਲਈ ਨਹੀਂ (NO) ਭੇਜੋ।"),
    "od": ("{date} ପାଇଁ ଆପଣଙ୍କ ଅର୍ଡର ନିଶ୍ଚିତ କରନ୍ତୁ:", "ମୋଟ", "ନିଶ୍ଚିତ କରିବାକୁ ହଁ (YES), ବାତିଲ କରିବାକୁ ନା (NO) ପଠାନ୍ତୁ।"),
}

# Accepted replies to a pending confirmation: English, romanised Hindi/Telugu, and each native script.
YES_WORDS = {
    "yes", "y", "confirm", "confirmed", "ok", "okay", "sure", "haan", "ha", "avunu", "sari",
    "हाँ", "हां", "हा", "जी", "ठीक",            # Hindi
    "అవును", "సరే", "హా",                       # Telugu
    "ஆம்", "சரி",                              # Tamil
    "ಹೌದು", "ಸರಿ",                              # Kannada
    "അതെ", "ശരി",                              # Malayalam
    "হ্যাঁ", "হ্যা", "ঠিক",                       # Bengali
    "હા",                                      # Gujarati
    "ਹਾਂ", "ਹਾਂਜੀ",                              # Punjabi
    "ହଁ",                                      # Odia
}
NO_WORDS = {
    "no", "n", "cancel", "stop", "nahi", "nako", "vaddu", "ledu",
    "नहीं", "नही", "मत",                        # Hindi
    "వద్దు", "లేదు",                             # Telugu
    "வேண்டாம்", "இல்லை",                         # Tamil
    "ಬೇಡ", "ಇಲ್ಲ",                               # Kannada
    "വേണ്ട", "ഇല്ല",                             # Malayalam
    "না",                                      # Bengali
    "ના",                                      # Gujarati
    "ਨਹੀਂ", "ਨਹੀ",                               # Punjabi
    "ନା", "ନାହିଁ",                               # Odia
}


def script_language(text: str) -> str:
    """Language of the first Indian script found in the text; otherwise English."""
    for low, high, language in SCRIPTS:
        if any(low <= ch <= high for ch in text):
            return language
    return "en"


def reply_word(message: str) -> str:
    """A one-word reply, normalised for the YES/NO check ("Haan." -> "haan", "అవును!" -> "అవును")."""
    return message.strip().lower().strip(".!।? ")


def order_header(language: str, date: str) -> str:
    return CONFIRM.get(language, CONFIRM["en"])[0].format(date=date)


def total_label(language: str) -> str:
    return CONFIRM.get(language, CONFIRM["en"])[1]


def confirm_prompt(language: str) -> str:
    return CONFIRM.get(language, CONFIRM["en"])[2]
