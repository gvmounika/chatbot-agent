"""The order confirmation follows the language of the message that asked for the order."""

from app.confirm_text import NO_WORDS, YES_WORDS, confirm_prompt, order_header, reply_word, script_language
from tests.test_chat import make_service, req


def test_script_language():
    assert script_language("20 milk tomorrow") == "en"
    assert script_language("kal 20 doodh bhejo") == "en"  # romanised Hindi stays English
    assert script_language("రేపు 20 పాలు") == "te"
    assert script_language("நாளை 20 பால்") == "ta"
    assert script_language("कल 20 दूध") == "hi"
    assert script_language("ನಾಳೆ 20 ಹಾಲು") == "kn"


def test_prompt_and_header_per_language():
    assert confirm_prompt("en") == "Reply YES to confirm or NO to cancel."
    assert "అవును (YES)" in confirm_prompt("te")
    assert "ஆம் (YES)" in confirm_prompt("ta")
    assert order_header("hi", "2026-12-05").startswith("2026-12-05")
    assert confirm_prompt("xx") == confirm_prompt("en")  # unknown -> English


def test_native_yes_no_words():
    for word in ("అవును", "ஆம்!", "हाँ।", "ಹೌದು", "Yes."):
        assert reply_word(word) in YES_WORDS, word
    for word in ("వద్దు", "வேண்டாம்", "नहीं", "ಬೇಡ", "No!"):
        assert reply_word(word) in NO_WORDS, word


async def test_telugu_order_gets_telugu_confirmation_and_native_yes_places_it():
    service, ofbiz = make_service()
    resp = await service.handle(req("20 toned milk 1 litre and 10 curd tomorrow కావాలి"))
    assert resp.awaiting_confirmation
    assert "మొత్తం: Rs 1430.00" in resp.reply
    assert resp.reply.endswith(confirm_prompt("te"))
    resp = await service.handle(req("అవును"))
    assert len(ofbiz.orders) == 1


async def test_tamil_no_cancels():
    service, ofbiz = make_service()
    resp = await service.handle(req("5 ghee வேண்டும்"))
    assert resp.reply.endswith(confirm_prompt("ta"))
    await service.handle(req("வேண்டாம்"))
    assert ofbiz.orders == {}


async def test_english_order_keeps_english_confirmation():
    service, _ = make_service()
    resp = await service.handle(req("5 ghee"))
    assert resp.reply.endswith("Reply YES to confirm or NO to cancel.")
    assert "Please confirm your order for" in resp.reply
