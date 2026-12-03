# Answers without the model: the fast path

Some questions come every day and need no thinking: "nifty kitna hai?",
"kya kaam baaki hai?", "desk theek hai?". A model turn for one of them asks
the model what to do, runs one tool, then asks the model again to say what
the tool returned: two calls, several seconds. The fast path answers such a
question first, before any model is asked: it reads the question itself,
runs the one read-only tool that answers it, and puts the result in a fixed
sentence in your language. In the tests that takes about a millisecond,
plus whatever the tool itself takes (a market feed's round trip, say).

It is on for everyone and learns nothing by itself. It also learns new
questions from your conversations, but only if you let Ira learn from what
you say.

## What it answers on the first day

| You ask | Ira reads | And answers |
| --- | --- | --- |
| "what is current nifty price?", "nifty kitna hai", "निफ्टी का भाव", "bank nifty kahan hai?", "sensex kya chal raha hai" | `market_quote`: the price from the market feed (`market:` in `ira.yaml`) | "NIFTY 50 is at 25,612.40, +0.32%, as of 14:05 IST." |
| "kya kaam baaki hai?", "what work is pending" | `note_read`: the one note whose title is about work ("Work list", "Kaam", "To do") | the note, word for word, with the day it changed |
| "my schedule", "aaj ka schedule" | `note_read`: the one note whose title is about your schedule ("Schedule", "Daily routine") | the note, word for word |
| "desk theek hai?", "is the morning all right?" | `trading_desk`, when the server loads such a read tool (as OpenFNO's desk tool is): your question, in your words | what the desk said, as it said it |

A built-in route whose tool this server does not have is simply not there.
If two notes are about work, the fast path does not choose between them:
the model does.

## How a question is read, without a model

1. **Its words.** Lower case, punctuation out, one spelling of each Hindi
   letter (with a nukta or without). "Bank nifty" and "बैंक निफ्टी" become one
   word.
2. **Filler goes**: "what is", "current", "abhi", "kya", "hai", "batao",
   "please", and the like, in English, Hinglish and Hindi.
3. **One word for one meaning.** A small table maps the three languages to
   one token: "bhav", "rate", "level", "भाव" and "price" are all `price`;
   "kitna", "kahan" and "where" are `amount`; "chal raha" and "doing" are
   `status`; "kaam" and "work" are `work`.
4. **Slots.** A symbol (NIFTY, BANKNIFTY, SENSEX, and whatever else the
   market feed has sent prices for) becomes `<symbol>`, its value kept
   aside; a note's title named in the question becomes `<title>`.
5. **Compared as a set**, against each route's patterns: the tokens both
   hold over all that either holds (Jaccard similarity). A route answers at
   0.75 or more, so a two-token pattern must match exactly, and a longer
   one may carry one word more.

**When unsure, it does not guess.** The model answers instead when:

- the question asks for anything to be done ("nifty becho", "schedule mein
  add karo", "खरीदो"): a word list in all three languages, whatever else
  the question says;
- it names two symbols, or matches no route well: "what is nifty" asks
  about NIFTY, not its price, and "where is nifty going" asks for a
  forecast;
- two routes that make different calls score within 0.1 of each other;
- it is longer than 12 words;
- the tool fails, times out or is over its rate limit;
- the result cannot be said in a sentence: no price, a price without its
  time, a note too long to read out on a call, or words in Devanagari for
  someone who asked never to get Devanagari.

Only Ira's own reads (your notes, the market feed) and a server's own read
tools take the fast path. Never a device's tools, a connection's, the web,
Drop or your feed: what those return is someone else's text, and the model
handles it as data.

## The answer

- **Live, every time.** The tool runs when you ask; no answer and no price
  is kept for later. (The market feed client shares one request among
  everyone asking within its `cache_seconds`, 3 by default, so that clients
  polling for Market mode cost the feed one request.)
- **With the data's own time**, in your time zone: "as of 14:05 IST". A
  price that is not live says when it was: "No live price for NIFTY 50 now.
  The last one was 25,607.20, -1.07%, at 15:29 IST on Fri 27 Nov." It never
  says the market is closed.
- **In your language**, as your reply setting says. With `en_hinglish`:
  English for English, Hinglish in Latin letters for Hindi or Hinglish
  ("NIFTY 50 abhi 25,612.40 par hai, +0.32%, 14:05 IST tak."), never
  Devanagari. With `auto`, Devanagari for Devanagari.
- **Kept like any answer.** The conversation holds the call, its result and
  the answer, so the model knows what was said if you ask more. The stream's
  `done` event says `said_in: "fast path"`, with the route's id (`route`)
  and how long it took (`fast_ms`), and the call is in **What Ira did**.

## Learning new questions

When a model turn ends with an answer made from **exactly one** successful
read-only call, and the question explains the call's arguments (the symbol
it named, the note it named, or the question itself), Ira records a
*candidate*: the question's tokens, the tool, the arguments as a template
with slots, the language and a count. Never the tool's result.

- **Promoted** (in use) once **two differently worded questions** came to
  the same tokens and the model made the same call for both: "nifty ka scene
  kya hai" and "bank nifty ka scene batao". Two separate decisions by the
  model that agree are evidence; one is not, and the same words twice add
  nothing. A **thumbs up** on such an answer promotes it at once.
- **Demoted** when it later fails or comes back empty, when the model
  answers its question with another call, or on a **thumbs down**. It is
  learned afresh from two new wordings; after a thumbs down, only from a
  thumbs up.
- A question that is only a symbol or a note's title ("what is nifty?") is
  never learned: too little to tell what was asked.
- A question a built-in route already answers is not learned again, nor one
  you switched off.

A thumbs down on a built-in route's answer switches that route off for you.

### Consent

Learning new routes uses the switches you already have under **What Ira
knows about you**: learning on, and **What you say** (the `conversation`
source) on. Both need your PIN to switch on. While either is off, nothing
is learned and learned routes rest: they are kept, but not used. A thumbs
up counts only with **Your thumbs** (`feedback`) on as well; a thumbs down
always counts. The built-in routes need no consent: they learn nothing.

## Seeing it, and switching it off

**What Ira knows about you** has a section **Answers without the model**:

- **Fast answers**: the switch for all of it. Switching it off or on never
  needs your PIN, since every route only calls a tool the model may call
  too.
- **Built in**: each built-in route the server has, with its own switch.
- **Learned from your questions**: each learned route, with the question it
  was learned from, what it does ("reads the price you name from the market
  feed"), whether it is in use, and **Forget it**.

Over the API, for your own routes only:

| Route | Does |
| --- | --- |
| `GET /v1/me/fast-path` | `FastPathView`: the switch, whether learning is on, the built-in routes and the learned ones |
| `PATCH /v1/me/fast-path` | `FastPathUpdate`: `on`, and `seeds` (`{"desk": false}`) |
| `DELETE /v1/me/fast-path/routes/{id}` | forget a learned route |

Learned routes are in **Export my data** and go with **Delete my data**.

## For a server's owner

- The routes live in the server's SQLite file, tables `fast_routes` and
  `fast_answers`, created when the server starts. Nothing to migrate by hand.
- Price questions need a market feed (`market:` in `ira.yaml`). Without one
  there is no `market_quote` tool, and the model answers them as before.
- `src/ira/fastpath/` holds it all: `words.py` reads a question,
  `answers.py` makes the sentence, `service.py` keeps the routes and decides.
