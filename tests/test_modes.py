"""Ira's modes: the phrases that switch them, what each changes, and the rules no mode breaks."""

import pytest

from ira.modes import (
    BATCH, DEFAULT_MODE, NOW, QUIET, Mode, ModeState, confirmation, delivery, prompt_lines,
    switch_request,
)


@pytest.mark.parametrize("text, mode", [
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
])
def test_a_switch_phrase_names_its_mode(text, mode):
    assert switch_request(text) is mode


@pytest.mark.parametrize("text", [
    "Ira, market?",                                  # a question about the market
    "Ira, aaj market kaisa raha?",
    "bas",                                           # "stop talking", not a mode
    "Ira, kaam ka kya hua?",
    "market mode kya hota hai aur kaise kaam karta hai",
    "",
])
def test_ordinary_messages_never_switch(text):
    assert switch_request(text) is None


def test_market_answers_short_and_numbers_first():
    assert "numbers first" in prompt_lines(Mode.MARKET)
    assert "yes" in prompt_lines(Mode.MARKET)        # approvals still asked for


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
