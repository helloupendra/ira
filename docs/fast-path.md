# Answers without the model: the fast path

Some questions come every day and need no thinking: "kya kaam baaki hai?",
"aaj ka schedule". A model turn for one of them asks the model what to do,
runs one tool, then asks the model again to say what the tool returned: two
calls, several seconds. The fast path answers such a question first, before
any model is asked: it reads the question itself, runs the one read-only
tool that answers it, and puts the result in a fixed sentence in your
language. In the tests that takes about a millisecond, plus whatever the
tool itself takes.

It is on for everyone and learns nothing by itself. It also learns new
questions from your conversations, but only if you let Ira learn from what
you say.

## What it answers on the first day

| You ask | Ira reads | And answers |
| --- | --- | --- |
| "kya kaam baaki hai?", "what work is pending" | `note_read`: the one note whose title is about work ("Work list", "To do") | the note, word for word, with the day it changed |
| "my schedule", "aaj ka schedule" | `note_read`: the one note whose title is about your schedule ("Schedule", "Daily routine") | the note, word for word |

A built-in route whose tool this server does not have is simply not there.
If two notes are about work, the fast path does not choose between them:
the model does.

## How a question is read, without a model

1. **Its words.** Lower case, punctuation out, one spelling of each Hindi
   letter (with a nukta or without). "To do" becomes one word.
2. **Filler goes**: "what is", "current", "abhi", "kya", "hai", "batao",
   "please", and the like, in English, Hinglish and Hindi.
3. **One word for one meaning.** A small table maps the three languages to
   one token: "task", "todo", "काम" and "work" are all `work`; "baaki",
   "remaining" and "बाकी" are `pending`; "routine" and "timetable" are
   `schedule`.
4. **Slots.** A note's title named in the question becomes `<title>`, its
   value kept aside.
5. **Compared as a set**, against each route's patterns: the tokens both
   hold over all that either holds (Jaccard similarity). A route answers at
   0.75 or more, so a two-token pattern must match exactly, and a longer
   one may carry one word more.

**When unsure, it does not guess.** The model answers instead when:

- the question asks for anything to be done ("schedule mein add karo",
  "note hatao", "लिखो"): a word list in all three languages, whatever else
  the question says;
- it matches no route well;
- two routes that make different calls score within 0.1 of each other;
- it is longer than 12 words;
- the tool fails, times out or is over its rate limit;
- the result cannot be said in a sentence: a note too long to read out on
  a call, or words in Devanagari for someone who asked never to get
  Devanagari.

Only Ira's own reads (your notes) and a server's own read tools take the
fast path. Never a device's tools, a connection's, the web, Drop or your
feed: what those return is someone else's text, and the model handles it as
data.

## The answer

- **Live, every time.** The tool runs when you ask; no answer is kept for
  later.
- **With the data's own time.** A note comes with the day it changed.
- **In your language**, as your reply setting says. With `en_hinglish`:
  English for English, Hinglish in Latin letters for Hindi or Hinglish,
  never Devanagari. With `auto`, Devanagari for Devanagari.
- **Kept like any answer.** The conversation holds the call, its result and
  the answer, so the model knows what was said if you ask more. The stream's
  `done` event says `said_in: "fast path"`, with the route's id (`route`)
  and how long it took (`fast_ms`), and the call is in **What Ira did**.

## Learning new questions

When a model turn ends with an answer made from **exactly one** successful
read-only call, and the question explains the call's arguments (the note
it named, or the question itself), Ira records a *candidate*: the
question's tokens, the tool, the arguments as a template with slots, the
language and a count. Never the tool's result.

- **Promoted** (in use) once **two differently worded questions** came to
  the same tokens and the model made the same call for both: "office wala
  note padho" and "office ke notes sunao". Two separate decisions by the
  model that agree are evidence; one is not, and the same words twice add
  nothing. A **thumbs up** on such an answer promotes it at once.
- **Demoted** when it later fails or comes back empty, when the model
  answers its question with another call, or on a **thumbs down**. It is
  learned afresh from two new wordings; after a thumbs down, only from a
  thumbs up.
- A question that is only a note's title ("office?") is never learned: too
  little to tell what was asked.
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
  was learned from, what it does ("reads the note you name"), whether it is
  in use, and **Forget it**.

Over the API, for your own routes only:

| Route | Does |
| --- | --- |
| `GET /v1/me/fast-path` | `FastPathView`: the switch, whether learning is on, the built-in routes and the learned ones |
| `PATCH /v1/me/fast-path` | `FastPathUpdate`: `on`, and `seeds` (`{"schedule": false}`) |
| `DELETE /v1/me/fast-path/routes/{id}` | forget a learned route |

Learned routes are in **Export my data** and go with **Delete my data**.

## For a server's owner

- The routes live in the server's SQLite file, tables `fast_routes` and
  `fast_answers`, created when the server starts. Nothing to migrate by hand.
- `src/ira/fastpath/` holds it all: `words.py` reads a question,
  `answers.py` makes the sentence, `service.py` keeps the routes and decides.
