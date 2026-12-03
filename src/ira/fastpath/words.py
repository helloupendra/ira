"""Reading a short question without a model, in English, Hinglish or Hindi.

"What is current nifty price?", "nifty kitna hai" and "निफ्टी का भाव" come out alike: filler
words go ("what is", "abhi", "kya", "hai"), words that mean the same thing in any of the three
languages become one token ("bhav", "rate" and "भाव" are all ``price``), and a symbol becomes
the slot ``<symbol>``, its value kept apart. What is left is compared as a set, so word order
and grammar do not matter: "nifty kitna hai" and "kitna hai nifty" are one question.

Nothing here guesses. A word it does not know stays a token of its own, and so lowers the
similarity to every route; a question that asks for something to be done (``acts``) is never
answered on the fast path at all.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

SYMBOL = "<symbol>"
TITLE = "<title>"
# Longer than this is not a quick question: the model reads it.
MAX_WORDS = 12

_JOINERS = re.compile("[\u200c\u200d]")
_NUKTA = "\u093c"
_POSSESSIVE = re.compile("['\u2019]s\\b")
# Latin letters, digits and Devanagari, without the danda (U+0964, U+0965).
_NOT_A_LETTER = re.compile("[^a-z0-9\u0900-\u0963\u0966-\u097f]+")


def clean(text: str) -> list[str]:
    """Its words, as typed: lower case, one spelling of each Devanagari letter (with a nukta or
    without, with joiners or without), no punctuation."""
    text = unicodedata.normalize("NFC", text).lower()
    text = _JOINERS.sub("", text).replace(_NUKTA, "")
    text = _POSSESSIVE.sub("", text).replace("'", "").replace("\u2019", "")
    return _NOT_A_LETTER.sub(" ", text).split()


def _words(text: str) -> set[str]:
    return {word for item in text.split() for word in clean(item)}


def _table(groups: dict[str, str]) -> dict[str, str]:
    """{word: token}, from {token: "its words, in all three languages"}."""
    return {word: token for token, words in groups.items() for word in _words(words)}


# Two words that are one: joined before anything else is read.
PHRASES = {
    tuple(clean(phrase)): word
    for phrase, word in {
        "bank nifty": "banknifty",
        "nifty bank": "banknifty",
        "nifty 50": "nifty",
        "nifty fifty": "nifty",
        "gift nifty": "giftnifty",
        "बैंक निफ्टी": "banknifty",
        "निफ्टी 50": "nifty",
        "गिफ्ट निफ्टी": "giftnifty",
        "how much": "kitna",
        "how many": "kitna",
        "all right": "ok",
        "to do": "todo",
    }.items()
}

# The symbols every market feed of Indian indices names, in the ways people say them. A feed's
# own keys are added to these (``read``'s ``symbols``).
SYMBOLS = {
    word: symbol
    for symbol, words in {
        "NIFTY": "nifty nifty50 निफ्टी निफटी",
        "BANKNIFTY": "banknifty बैंकनिफ्टी",
        "SENSEX": "sensex सेंसेक्स सैंसेक्स",
        "GIFTNIFTY": "giftnifty",
    }.items()
    for word in _words(words)
}

# Words that mean one thing, whichever language they are in.
CONCEPTS = _table(
    {
        "price": "price prices rate rates bhav bhaav bhao daam keemat kimat qeemat quote ltp "
        "level levels value भाव दाम कीमत क़ीमत रेट प्राइस लेवल",
        # How much, or where: "nifty kitna hai", "where is nifty", "nifty kahan hai".
        "amount": "kitna kitni kitne kitana kahan kahaan kaha where कितना कितनी कितने कहां कहाँ",
        "work": "work kaam task tasks todo todos backlog काम कार्य टास्क",
        "pending": "pending baaki baki bacha remaining left बाकी बचा पेंडिंग",
        "list": "list lists suchi सूची लिस्ट",
        "schedule": "schedule schedules shedule timetable agenda routine शेड्यूल दिनचर्या टाइमटेबल",
        "notes": "note notes नोट नोट्स",
        "desk": "desk डेस्क",
        "morning": "morning subah suba सुबह",
        "ok": "ok okay theek thik fine alright sahi badhiya ठीक सही बढ़िया",
        # How it is going: "nifty kya chal raha hai", "how is the desk doing".
        "status": "status haal halat condition chal going doing स्टेटस हाल हालत चल",
    }
)

# Words that carry no meaning of their own in a short question.
FILLER = _words(
    # English
    "what which is are was were be am the a an current currently now right today todays "
    "latest live please pls plz kindly tell me my mine i you your can could would will do does "
    "show give check let know about of for on in at to how there here it this that any anything "
    "everything all trading read "
    # Hinglish
    "kya kyaa hai hain he h tha thi ka ki ke ko se me mein main mai mera meri mere mujhe "
    "hamara humara apna apni abhi aaj aj ji zara jara bhai yaar batao btao bata bta bataiye "
    "batayiye batayein batana btana bolo dikhao dekho dekh sab sabkuch koi kuch raha "
    "rahi rahe padho padh sunao hey hello hi ira na naa ab toh wala wali wale baare kaisa kaisi "
    "kaise "
    # Hindi
    "क्या है हैं था थी का की के को से में मेरा मेरी मेरे मुझे हमारा अपना अभी आज जी ज़रा भाई "
    "प्लीज़ बताओ बताइए बताएं बता बताना दिखाओ दिखाइए देखो सब कोई कुछ रहा रही रहे करंट कैसा कैसे "
    "वर्तमान इरा पढ़ो सुनाओ"
)

# Words that ask for something to be done: a question with one is never answered here, whatever
# else it says, so "nifty becho" or "schedule mein add karo" always reaches the model.
ACTIONS = _words(
    # English
    "buy sell exit close stop start restart cancel delete remove erase clear send text message "
    "call dial open launch play pause resume set add save write update change edit modify "
    "switch turn enable disable book pay transfer remind order place square deploy kill run "
    "approve reject confirm mark forget remember create make put move "
    # Hinglish
    "karo kro kar kardo karna karni karne karde kijiye kijie karein kariye karenge band chalu "
    "chaalu shuru khareedo kharido kharid khareed becho bech bhejo bhej lagao laga lagana hatao "
    "hata mitao mita likho likh banao bana daalo dalo daal rakho rakh dilao dilana roko rok "
    "chalao bulao kholo khol "
    # Hindi
    "करो कर करना करें कीजिए करिए बंद चालू शुरू खरीदो खरीद बेचो बेच भेजो भेज लगाओ लगा हटाओ हटा "
    "मिटाओ लिखो बनाओ डालो रखो रोको चलाओ खोलो याद"
)


@dataclass(frozen=True)
class Question:
    text: str  # as they said it
    tokens: frozenset[str]  # what it asks, as tokens; <symbol> for a symbol
    symbols: tuple[str, ...]  # the symbols it names, in order, each once: ("NIFTY",)
    wording: str  # its words with each symbol as <symbol>: "what is current <symbol> price"
    acts: bool  # it asks for something to be done


def _joined(words: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(words):
        pair = tuple(words[i : i + 2])
        if len(pair) == 2 and pair in PHRASES:
            out.append(PHRASES[pair])
            i += 2
        else:
            out.append(words[i])
            i += 1
    return out


def symbol_words(keys: list[str]) -> dict[str, str]:
    """{word: symbol} for a market feed's own keys ("RELIANCE"), as a question would name them."""
    out = {}
    for key in keys:
        word = "".join(clean(str(key)))
        # A key that is also a word of a question ("LIVE") is left to mean that word.
        if word and not word.isdigit() and word not in FILLER | ACTIONS | CONCEPTS.keys():
            out[word] = str(key).upper()
    return out


def read(text: str, symbols: Mapping[str, str] | None = None) -> Question | None:
    """The question as tokens, or None when it is empty or too long to be a quick one."""
    words = _joined(clean(text))
    if not words or len(words) > MAX_WORDS:
        return None
    known = {**(symbols or {}), **SYMBOLS}
    tokens: set[str] = set()
    found: list[str] = []
    shown: list[str] = []
    acts = False
    for word in words:
        acts = acts or word in ACTIONS
        if word in known:
            if known[word] not in found:
                found.append(known[word])
            tokens.add(SYMBOL)
            shown.append(SYMBOL)
            continue
        shown.append(word)
        if word not in FILLER:
            tokens.add(CONCEPTS.get(word, word))
    return Question(text.strip(), frozenset(tokens), tuple(found), " ".join(shown), acts)


def similarity(a: frozenset[str], b: frozenset[str]) -> float:
    """How alike two token sets are: what they share over all they hold (Jaccard), 0 to 1."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def title_tokens(title: str) -> frozenset[str]:
    """A note's title as tokens, to find it named in a question ("office wala note padho")."""
    question = read(title)
    return question.tokens - {SYMBOL} if question else frozenset()
