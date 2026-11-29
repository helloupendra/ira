"""Ira's modes: the phrases that switch them, what each changes, and the rules no mode breaks."""

import pytest

from ira.modes import (
    BATCH,
    DEFAULT_MODE,
    NOW,
    QUIET,
    Mode,
    ModeState,
    confirmation,
    delivery,
    prompt_lines,
    switch_request,
)


@pytest.mark.parametrize(
    "text, mode",
    [
        ("Ira, market mode", Mode.MARKET),
        ("Hey Ira trading mode on", Mode.MARKET),
        ("ira market shuru karo", Mode.MARKET),
        ("इरा, मार्केट मोड", Mode.MARKET),
        ("Ira, let's start work", Mode.KAAM),
        ("Ira lets start work please", Mode.KAAM),
        ("kaam shuru", Mode.KAAM),
        ("Ira, work mode", Mode.KAAM),
        ("इरा, काम शुरू", Mode.KAAM),
        ("Ira, sukoon", Mode.SUKOON),
        ("Ira normal mode kar do", Mode.SUKOON),
        ("सुकून", Mode.SUKOON),
        # What the owner said on 29 Nov 2026, as speech-to-text wrote it.
        ("In aggressive mode.", Mode.MARKET),
        ("इरा चलो काम शुरू करते हैं।", Mode.KAAM),
        ("तुम मेरे लिए मार्केट मोड में ओन हो जाओ", Mode.MARKET),
        # The names he uses: calm, work, aggressive.
        ("Ira, calm mode", Mode.SUKOON),
        ("calm", Mode.SUKOON),
        ("Ira, work mode on karo", Mode.KAAM),
        ("aggressive mode chalu karo", Mode.MARKET),
        ("normal mood mein jao", Mode.SUKOON),
        ("इरा, शांत", Mode.SUKOON),
        ("इरा, मार्केट मोड।", Mode.MARKET),
        # As Amazon Transcribe wrote Polly's spoken switches on 29 Nov 2026.
        ("ऐरा, चलो काम शुरू करते हैं।", Mode.KAAM),
        ("ईरा, एग्रेसिव मोडे", Mode.MARKET),
        ("Era market mode on Karo.", Mode.MARKET),
        ("Era sukkun mode on kdo.", Mode.SUKOON),
    ],
)
def test_a_switch_phrase_names_its_mode(text, mode):
    assert switch_request(text) is mode


@pytest.mark.parametrize(
    "text",
    [
        "Ira, market?",  # a question about the market
        "Ira, aaj market kaisa raha?",
        "bas",  # "stop talking", not a mode
        "Ira, kaam ka kya hua?",
        "market mode kya hota hai aur kaise kaam karta hai",
        "",
        # A switch inside a longer sentence goes to the model, which has mode_switch.
        "ठीक है मैं देखता हूँ इसको तुम मेरे लिए एक काम करो तुम मेरे लिए मार्केट मोड में ओन हो जाओ।",
        "volume kam karo",  # "kam" is less here
        "kaam karna hai",
        "kya tum market mode mein ho",
        "market aur kaam mode",  # two modes: not a switch
    ],
)
def test_ordinary_messages_never_switch(text):
    assert switch_request(text) is None


def test_market_answers_short_and_numbers_first():
    assert "numbers first" in prompt_lines(Mode.MARKET)
    assert "yes" in prompt_lines(Mode.MARKET)  # approvals still asked for


def test_sukoon_is_iras_own_voice():
    assert prompt_lines(Mode.SUKOON) == ""


@pytest.mark.parametrize("mode", list(Mode))
def test_urgent_alerts_reach_the_person_in_every_mode(mode):
    assert delivery(mode, "urgent") == NOW


def test_each_mode_routes_the_rest_its_own_way():
    assert delivery(Mode.MARKET, "info") == NOW
    assert delivery(Mode.KAAM, "normal") == BATCH
    assert delivery(Mode.SUKOON, "normal") == NOW
    assert delivery(Mode.SUKOON, "info") == QUIET


def test_a_context_mode_gives_way_to_the_default_when_its_time_is_up():
    state = ModeState(Mode.MARKET, "context", since=100.0, until=200.0)
    assert state.current(150.0).mode is Mode.MARKET
    assert state.current(200.0).mode is DEFAULT_MODE


def test_context_never_overrides_the_persons_own_choice():
    assert not ModeState(Mode.KAAM, "voice").allows_context()
    assert not ModeState(Mode.KAAM, "hand").allows_context()
    assert ModeState(Mode.SUKOON, "default").allows_context()
    assert ModeState(Mode.MARKET, "context").allows_context()


def test_the_confirmation_is_short():
    assert confirmation(Mode.KAAM) == "Kaam mode on."


class FakeSettings:
    def __init__(self):
        self.values = {}

    def value(self, user_id, key):
        return self.values.get((user_id, key))

    def set(self, user_id, key, value):
        self.values[(user_id, key)] = value


def test_the_keeper_remembers_each_persons_mode():
    from ira.modes import ModeKeeper

    keeper = ModeKeeper(FakeSettings(), clock=lambda: 1000.0)
    assert keeper.get(7).mode is DEFAULT_MODE
    keeper.set(7, Mode.MARKET, "voice")
    assert keeper.get(7).mode is Mode.MARKET and keeper.get(7).source == "voice"
    assert keeper.get(8).mode is DEFAULT_MODE  # nobody else's


def test_a_suggestion_never_replaces_a_mode_the_person_chose():
    from ira.modes import ModeKeeper

    now = [1000.0]
    keeper = ModeKeeper(FakeSettings(), clock=lambda: now[0])
    assert keeper.suggest(7, Mode.MARKET, until=2000.0).mode is Mode.MARKET
    keeper.set(7, Mode.KAAM, "hand")
    assert keeper.suggest(7, Mode.MARKET, until=3000.0) is None
    assert keeper.get(7).mode is Mode.KAAM


def test_a_suggested_mode_ends_on_time():
    from ira.modes import ModeKeeper

    now = [1000.0]
    keeper = ModeKeeper(FakeSettings(), clock=lambda: now[0])
    keeper.suggest(7, Mode.MARKET, until=2000.0)
    now[0] = 2500.0
    assert keeper.get(7).mode is DEFAULT_MODE


def test_a_broken_stored_mode_reads_as_the_default():
    from ira.modes import ModeKeeper

    settings = FakeSettings()
    settings.set(7, "mode", {"mode": "turbo"})
    assert ModeKeeper(settings).get(7).mode is DEFAULT_MODE
