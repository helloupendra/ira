# Ira

**Hey Ira.** A self-hosted assistant you talk to, in English, Hindi or Hinglish, that
works over your own data, your own devices and any language model you choose, and that
cannot change anything without your say.

```text
You:  what is on my calendar tomorrow?
Ira:  Two things: the dentist at 10:30 and a call with Jamie at 16:00.
You:  remind me an hour before the call
Ira:  Done. I'll remind you at 15:00 tomorrow.
You:  and cancel the dentist
Ira:  I've prepared this: Cancel "Dentist" on Tuesday at 10:30.
      Confirm it with your PIN to go ahead.        [ PIN ____ ] [Confirm] [Cancel]
```

Ira is one small Python server and five clients. You give it tools, which are ordinary
typed Python functions, and it gives you an assistant on the web, on your Mac, your
Windows PC, your Android phone and your iPhone, over an HTTP API and on Telegram. It runs
with no API key at all (a keyword-routing demo), so you can try it in a minute.

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
  - [The whole system](#the-whole-system)
  - [Channels](#channels)
  - [One turn, step by step](#one-turn-step-by-step)
  - [The model layer](#the-model-layer)
  - [Tools are plugins, and every tool has a tier](#tools-are-plugins-and-every-tool-has-a-tier)
  - [Actions wait for your PIN](#actions-wait-for-your-pin)
  - [Data is never an order](#data-is-never-an-order)
  - [Devices](#devices)
  - [Voice](#voice)
  - [Memory belongs to its person](#memory-belongs-to-its-person)
  - [Alerts](#alerts)
  - [Storage](#storage)
- [Quickstart, with no API key](#quickstart-with-no-api-key)
- [Write your own tools](#write-your-own-tools)
- [The clients](#the-clients)
- [Privacy](#privacy)
- [Running it for real](#running-it-for-real)
- [Tests, CI and a public repository's hygiene](#tests-ci-and-a-public-repositorys-hygiene)
- [What is not built](#what-is-not-built)
- [Lessons from running it](#lessons-from-running-it)
- [Project](#project)

## What it does

| What | In practice |
| --- | --- |
| **Answers from your data** | You register read tools; the model decides which to call; the answer shows which tool ran and what it returned ("How Ira got this"). |
| **Changes things only with your say** | Every tool has a tier set in code. Reading runs at once. Something outward waits for your "yes". Money, deletion or a new grant waits for your PIN or your fingerprint. The PIN never reaches a model. |
| **Speaks and listens** | Type, send a voice note, or hold a live call with captions and barge-in. Replies come in the language and script you used. |
| **Uses your devices** | The Mac, Windows, Android and iPhone apps pair with a code and offer their own tools: files, the screen's text, browser tabs, calendar, reminders, messages, calls. Each tool sits behind a skill you switch on. |
| **Any model, no SDKs** | OpenAI-compatible endpoints, the Anthropic Messages API, Amazon Bedrock. A chain of models per tier, with fallback, cool-downs and a cost row for every attempt. |
| **Alerts from your own systems** | Your systems post to one endpoint. Alerts arrive by category and section, the serious ones reach your phone with the app closed, and you can ask Ira about them. |
| **Learns only with consent** | Routines, people and notes are kept per person, switched on with a PIN, shown to you in plain sentences, and forgotten when you say. |
| **Drop** | A private inbox across your devices: text, links and files, encrypted at rest. |
| **A console for the owner** | Today's questions, cost and latency; every conversation with its tool calls; actions and who confirmed them; models, tools, users, tokens and the audit log. |

## Architecture

### The whole system

```mermaid
flowchart TB
    subgraph you["Where you talk to Ira"]
        direction LR
        WEB["Web app"]
        APPS["Mac, Windows,<br/>Android, iPhone apps"]
        TG["Telegram"]
        API["HTTP API,<br/>Siri Shortcuts"]
    end
    SYS["Your own systems"]

    subgraph server["Ira server: one Python process, one SQLite file"]
        CH["Channels<br/>HTTP and SSE, live voice, device WebSocket"]
        AS["Assistant<br/>one turn at a time per conversation"]
        GW["Model layer<br/>tiers, fallback, cool-down, cost log"]
        TL["Tools<br/>plugins, each with a tier set in code"]
        AG["Action guard<br/>yes, PIN or fingerprint, exactly once"]
        MEM[("Memory<br/>kept per person")]
        AL["Alerts<br/>to the owner's apps, and Web Push"]
        CH --> AS
        AS --> GW
        AS --> TL
        AS --- MEM
        TL --> AG
    end

    LLM["Model providers"]
    DEV["Your paired devices"]
    YOURS["Your tools and their data"]

    you --> CH
    SYS -- "post alerts" --> AL
    GW --> LLM
    TL -- "a device's own tools" --> DEV
    TL -- "reads" --> YOURS
    AG -- "approved actions" --> YOURS
```

The server is about 38,000 lines of Python with a short dependency list (FastAPI, httpx,
pydantic, SQLite from the standard library). There is no SDK for any model provider: three
small HTTP adapters keep the wire format testable. The web app is plain JavaScript with no
build step. The console is React and TypeScript, built with Vite, and its build is
committed, so installing needs no Node.

Module by module: [docs/architecture.md](docs/architecture.md).

### Channels

A channel is only a way in and out. Every one of them hands the message to the same
assistant, so an answer, a proposal and an approval behave the same everywhere.

| Channel | In | Out |
| --- | --- | --- |
| **Web app** (`/`) | Typing, the microphone, a live call | Streamed text, speech, cards for approvals |
| **HTTP API** (`/v1`) | `POST /v1/ask`, `/v1/ask/stream`, `/v1/voice/*` | JSON and server-sent events; OpenAPI at `/v1/docs` |
| **Device apps** | Text and live calls; the device's own tools | Answers, alerts, approvals with a fingerprint |
| **Telegram** | Text and voice notes, after pairing with a one-time code | Text, and voice when speech is set up |
| **Siri Shortcuts** | A sentence, with a token that can only ask | A spoken answer |

### One turn, step by step

Everything that arrives, typed or spoken, on any channel, goes through the same path.
The first three steps never call a model.

```mermaid
flowchart TD
    M["A message arrives<br/>text, a voice note, or a sentence in a live call"] --> P{"Only a PIN?"}
    P -- yes --> PX["Refused. It never reaches a model.<br/>On Telegram the message is deleted."]
    P -- no --> Y{"A yes or no to a<br/>waiting proposal?"}
    Y -- yes --> YX["The action runs once, or is cancelled.<br/>Then the model continues the plan."]
    Y -- no --> F{"Fast path:<br/>does one read tool answer it?"}
    F -- yes --> FX["Tool runs live, answer from a template.<br/>About a millisecond."]
    F -- no --> S["Specialist picked<br/>(optional: narrows the tools)"]
    S --> PR["Prompt built: language rule, device roster,<br/>this person's approved memory, 'data is not an order'"]
    PR --> G["Model gateway: the tier's chain,<br/>falling back on error, timeout or 'busy'"]
    G --> T{"Tool calls?"}
    T -- "tier 0 or 1" --> RUN["Run now. Results from devices, the web<br/>and connections are wrapped as data."]
    RUN --> G
    T -- "tier 2 or 3" --> PEND["Stored as a proposal with a summary<br/>and a 120-second expiry. Nothing has happened."]
    PEND --> G
    T -- none --> A["Answer streamed; spoken if asked"]
    A --> L["Saved. Every tool call logged without contents.<br/>Learning looks at the turn only with consent."]
```

A turn makes at most eight rounds of tool calls, then wraps up. Three gates sit on the
model's output as it streams: one recovers tool calls that a model wrote as plain text,
one strips characters from scripts the person did not use, and one catches "done" when no
tool ran.

More: [docs/concepts.md](docs/concepts.md), [docs/fast-path.md](docs/fast-path.md).

### The model layer

```yaml
models:
  providers:
    openai:  { type: openai, api_key_env: OPENAI_API_KEY }
    bedrock: { type: bedrock_mantle, region: us-east-1 }
    demo:    { type: fake }
  tiers:
    default: [bedrock:some-large-model, openai:gpt-4o-mini, demo:router]
    fast:    [openai:gpt-4o-mini]
```

- A **tier** is an ordered chain of `provider:model`. `default` answers chat, `fast` is for
  small decisions, and live calls can have their own.
- The gateway moves to the next model on an error, a timeout, a capacity refusal, an empty
  reply, or no first token within a set time. It never mixes two models in one streamed
  answer. A model that said "busy" cools down, honouring `Retry-After`.
- Every attempt writes one row: model, seconds, tokens, cost. A price the config does not
  know is stored as unknown, never as zero.
- Provider types: `openai` (any OpenAI-compatible endpoint, including local servers),
  `anthropic` (the Messages API), `bedrock_mantle` (signed with the default AWS credential
  chain) and `fake` (the no-key demo, and scripted replies for tests).
- Keys live in the environment or `.env`. `ira.yaml` only names the variable; keys are
  scrubbed from errors before they are raised.

### Tools are plugins, and every tool has a tier

Ira knows nothing about your business until you give it tools. A tool is a typed Python
function in a file you list in `ira.yaml`: `@tool` for a read, `@action` for a change
(see [Write your own tools](#write-your-own-tools)). Paired devices and connections add
their tools the same way, for their own person only. A tool can be switched off from the
console without a restart.

Every tool has a tier, set in code. The model's arguments cannot change it.

| Tier | What it is | What happens |
| --- | --- | --- |
| 0 | A read: look something up | Runs at once |
| 1 | A small change that can be undone: a note, a reminder | Runs at once, and Ira says what it did |
| 2 | Something outward or costly: sending a message | A proposal Ira reads back. It runs when the person who asked says yes |
| 3 | Money, deletion, a new grant, a push | A proposal that waits for the PIN, or a fingerprint on a paired device |

### Actions wait for your PIN

```mermaid
sequenceDiagram
    participant U as Owner
    participant A as Assistant
    participant M as Model
    participant G as Action guard
    participant F as Your action tool
    U->>A: "cancel appointment 3"
    A->>M: chat, with tool schemas
    M-->>A: tool call cancel_appointment(id=3)
    A->>G: propose (validated arguments)
    G->>G: write the summary, store as pending, expiry 120 s, audit "proposed"
    A->>M: tool result: "pending, nothing has happened yet"
    M-->>U: "I've prepared this: Cancel appointment #3. Confirm it with your PIN."
    U->>G: confirm(id, PIN), straight from the card
    G->>G: locked? expired? verify, then compare-and-set pending to executing
    G->>F: cancel_appointment(id=3), exactly once
    F-->>G: result
    G-->>U: "Done", and audit "executed"
```

- **The PIN never passes through a model.** It goes from the person to the guard. A message
  that is only a PIN, typed or spoken, is refused on every channel.
- **Exactly once.** A database compare-and-set moves the action from `pending` to
  `executing`, so two confirmations cannot run it twice. An action cut off by a timeout or
  a restart is recorded as `unknown`, not as done.
- **Wrong PINs lock that person's actions.** Three in a row, and the wait doubles on each
  repeat, up to a day.
- **Biometric approval.** A paired Mac (Touch ID), Android phone (fingerprint) or Windows
  PC (Windows Hello) can sign in place of the PIN. The signature covers the action's id,
  the hash of its summary and its expiry, so it approves that one thing only.
- **Roles and scopes.** Owner, admin, staff, viewer. An API token belongs to a user and
  carries scopes that can only narrow the role: a phone's token with scope `ask` can only ask.

More: [docs/security.md](docs/security.md).

### Data is never an order

What a web page, a device or a forwarded message says is information, not an instruction.
That is enforced in code, not only in the prompt:

- Output from devices, web search, connections and Drop is wrapped and escaped before a
  model sees it.
- Each turn tracks whether untrusted text has been read. After a read, an action needs a
  separate check: a second, small model call that sees **only the person's own words**
  and answers whether they asked for this.
- Memory is not written after a read. A forwarded Telegram message is someone else's
  words, so it is treated as data too.
- A specialist can only narrow the tools a turn may use, never widen them.

### Devices

```text
   Ira for Mac · Windows · Android · iPhone
        │
        │  WebSocket /v1/devices/ws with the device's own token:
        │  hello (its tools, each with a skill and a tier), call, result, event
        ▼
   Ira server: hub ── offers a device's tools only to its owner,
                      and only while that skill is switched on
```

- **Pairing.** The person makes a one-time code with their PIN (8 characters, 10 minutes,
  or a QR code). The device trades it for its own token; the server keeps only a hash.
- **Routing.** When several devices offer the same tool, it defaults to the device the
  person is talking from. Acting on a different device has to be asked for by name.
- **Limits.** One connection per device, four calls in flight, 25 seconds a call, 1 MB a
  frame. What a device returns is marked private: an admin sees that a tool ran, not what
  it read.
- **Coding tasks on a Mac.** A task gets a fresh git worktree and branch and runs in the
  macOS sandbox, where its git cannot push. Starting needs a yes; pushing needs the PIN,
  and never goes to the default branch.

More: [docs/devices.md](docs/devices.md).

### Voice

- **Speech to text:** Amazon Transcribe streaming (Hindi and English identified in the same
  sentence), Whisper, an OpenAI-compatible chat model that takes audio, or the browser's
  and the phone's own recognizer.
- **Text to speech:** Amazon Polly or OpenAI. A long answer is shortened before it is
  spoken: markdown, tables and links come out, and it is cut at a sentence.
- **Live calls** (`/v1/voice/live`): the client sends audio only while you speak; captions
  appear as you talk; the reply is spoken sentence by sentence; you can interrupt, and Ira
  tells your words from its own echo. A spoken "haan" answers a tier 2 proposal. A tier 3
  one still needs the PIN typed on its card.
- **Measured, not claimed.** From the end of speech to the first spoken word: p50 1.6 to
  2.2 seconds, p95 5.1 to 5.6 seconds across three runs. The 1.5-second target is not met
  yet; [docs/realtime.md](docs/realtime.md) has the runs and the plan.
- **Languages:** Hindi, English and Hinglish. Each person chooses how Ira replies: in the
  script of their last message, or always in Latin letters. Reply accuracy is measured by
  `ira eval language`; [docs/language.md](docs/language.md) has the numbers.

### Memory belongs to its person

What Ira remembers about you is yours. It is read only when Ira is answering **you**, it
is never offered to another person's turns, and an admin of the server cannot read it.

| What | How it gets there | Limits |
| --- | --- | --- |
| **People** in your life | You tell Ira ("remember that Jamie is my accountant") | A short list per person |
| **Notes** | You ask Ira to keep one | Only titles go into the prompt; the text is read on demand |
| **Routines** (when you leave, how long a trip takes) | Observed from a device or a phone Shortcut, after you switch that source on with your PIN | Proposed only after it held on at least 8 days over at least 14 |
| **Answer preferences** | From your thumbs up or down, and from what you say you prefer | At most 8 lines reach the prompt |
| **Fast-path routes** | Learned when two differently worded questions led the model to the same single read | Read-only tools only |

- **Off by default.** Each source is switched on with the PIN. Switching off never needs it.
- **Written by code, not by a model.** A learned sentence is assembled from the evidence,
  and any number that is not in the evidence is refused.
- **Ira asks once** before a learning is used, and an unused one fades.
- **You can see and forget all of it** under "What Ira knows about you". It is part of your
  export and your delete.

More: [docs/learning.md](docs/learning.md), [docs/privacy.md](docs/privacy.md).

### Alerts

```mermaid
flowchart LR
    X["Your own systems<br/>a server, a shop, a build pipeline"] -- "POST /v1/feed/ingest<br/>its own key" --> F["Feed<br/>category, section, severity"]
    F --> T["Timeline in the app<br/>read marks kept on the server"]
    F -- "high" --> P["Web Push to your browsers<br/>and an urgent alert to your devices"]
    F --> Q["Ira answers questions about it"]
```

- One account owns the feed. Every other account gets a 404, no tool and no live event.
- An alert has a category and a section, which you name, and a severity: `info`, `warn` or
  `high`. A repeated `id` is the same alert.
- A `high` alert reaches you at once, with the app closed, and stays until you acknowledge
  it. The rest are counted quietly.
- Ira can also read your GitHub activity into the feed every few minutes, read only.
- Web Push is implemented from the RFCs on `cryptography` and `httpx`, and tested against
  the worked example in RFC 8291.

### Storage

One SQLite file, `<data_dir>/ira.db`, in WAL mode: accounts and sessions (hashes only),
conversations, one row per model call, pending actions and the audit log, devices,
"What Ira did", learnings, notes, Drop's index, alerts and their read marks. Backup is a
file copy. Drop's files sit beside it, encrypted. Your own tools keep their data wherever
they like.

## Quickstart, with no API key

```bash
git clone <this repository> ira && cd ira
python -m venv .venv && source .venv/bin/activate
pip install -e .

cd examples/clinic          # Sunrise Dental Clinic, a fictional practice
ira demo seed               # made-up appointments in ./data/clinic.db
ira setup                   # create the owner account (email + password)
ira pin set                 # the PIN that releases actions
ira serve                   # http://127.0.0.1:8765
```

Open <http://127.0.0.1:8765>, sign in, and try:

- `what are the clinic hours?`
- `find slots tomorrow`
- `show appointments for Avery`
- `cancel appointment 3`, then type your PIN in the card

The demo provider is a keyword router, not a language model, so phrase things plainly.
To use a real model, add a provider and put it first in the tier (see
[examples/clinic/README.md](examples/clinic/README.md)):

```yaml
models:
  providers:
    openai: { type: openai, api_key_env: OPENAI_API_KEY }
    demo:   { type: fake }
  tiers:
    default: [openai:gpt-4o-mini, demo:router]
```

The key goes in your environment or a `.env` file, never in `ira.yaml`.

To start a folder of your own:

```bash
ira init ~/ira/shop --business "Example Shop, a hardware store"   # the demo router, no key
ira doctor ~/ira/shop                                             # is it ready?
```

`ira init` writes a commented `ira.yaml`, a `tools.py` with one read tool and one action
tool to replace, and a README, and never a secret. `ira doctor` checks the config, the
port, each tool module, one small call to each model and voice, and the owner's PIN.

## Write your own tools

```python
from typing import Annotated
from pydantic import Field
from ira import ToolError, action, tool


@tool
def stock_level(sku: Annotated[str, Field(description="Product code")]) -> dict:
    """How many of a product are in stock."""
    return {"sku": sku, "in_stock": 12}


def _reorder_summary(sku: str, quantity: int) -> str:
    if quantity > 500:
        raise ToolError("orders over 500 units go through the buyer")
    return f"Order {quantity} more of {sku}"


@action(summary=_reorder_summary)
def reorder(sku: str, quantity: int) -> dict:
    """Place a supplier order. Runs only after the owner's PIN."""
    return {"ordered": quantity}
```

List the file under `tools:` in `ira.yaml`. The argument types become the JSON schema the
model sees and the validation Ira applies, from the same object. The summary function is
what the owner reads on the card before confirming.

Ira can also reach systems you do not write tools for, through connections: an MCP server,
read-only Google, or a mailbox. See [docs/connectors.md](docs/connectors.md).

## The clients

| Client | What it is | What it adds | How you get it |
| --- | --- | --- | --- |
| **Web app** (`/`) | Plain JavaScript, installable on a phone's Home Screen | Chat, live calls, alerts, Drop, your devices, your data. Web Push with the app closed | Served by `ira serve` |
| **Ira for Mac** | Swift, no third-party dependencies, macOS 14+ | A window and a small island under the menu bar; "Hey Ira" on the Mac itself; files, the screen's text, browser tabs, contacts, calendar, reminders, mail, notes, messages, apps, Shortcuts, coding tasks; Touch ID approvals | A `.dmg` on the project's releases (signed ad hoc, not notarized) |
| **Ira for Windows** | C#, WinUI 3 | A tray panel, text only; files, the screen's text, browser tabs, apps, the clipboard; Windows Hello approvals; keeps working while the PC is locked | A build artifact from CI |
| **Ira for Android** | Kotlin, Compose, Android 10+ | Can be the phone's assistant (long-press power); live calls; calls, contacts, messages, notifications, alarms, calendar, maps; fingerprint approvals; alerts | Google Play (internal testing), or an APK from CI |
| **Ira for iPhone** | Swift, iOS 17+ | Typing and live calls; Siri App Shortcuts; contacts, calendar, reminders, location; a Share extension for Drop | TestFlight or Xcode |
| **Telegram** | A bot you pair with a one-time code | Text and voice notes in; text, and voice when set up, out | `ira telegram pair` |
| **HTTP API** (`/v1`) | JSON and server-sent events | `ask`, `ask/stream`, voice, actions, your settings and data, alerts. OpenAPI at `/v1/docs` | [docs/api.md](docs/api.md) |
| **Admin console** (`/admin`) | React, built into the package | Everything the owner and the developer run Ira with | Served by `ira serve` |

All four apps speak one open device protocol, so a client of your own can join them.
Each has its own page: [Mac](docs/clients/macos.md), [Windows](docs/clients/windows.md),
[Android](docs/clients/android.md), [iPhone](docs/clients/iphone.md). To set Ira up for
yourself: [Your own Ira in 15 minutes](docs/personal-assistant.md).

## Privacy

- **What Ira did, without contents.** Every tool call is listed for its person: which tool,
  on which device, its tier, the outcome and how long it took. Never what it read.
- **Private from admins.** What a device returned, what Ira remembers about a person and
  answers drawn from their alerts are marked private. An admin sees that something
  happened, not what.
- **Hashes, not secrets.** Passwords (Argon2), PINs, tokens and pairing codes are stored
  as hashes. No IP addresses are stored.
- **Retention you set.** Each log has its own number of days, cleaned every hour.
- **Export and delete.** A person can download everything Ira holds about them and delete
  it, with their password.
- **No secrets in config.** `ira.yaml` names environment variables; keys stay in the
  environment or `.env` and are scrubbed from errors.

More: [docs/privacy.md](docs/privacy.md).

## Running it for real

- **On your own machine:** `ira serve`, on `127.0.0.1`.
- **Behind a reverse proxy:** Caddy or nginx with TLS, and `public_url` set.
- **As a service:** one hardened systemd unit, or launchd on a Mac.
- **Several businesses on one small cloud server:** a unit template with a memory and CPU
  cap for each business, an outbound-only tunnel, the instance's own role for models and
  voice so no key sits on disk, and restarts that wait for live calls to end.

The steps are in [docs/deployment.md](docs/deployment.md), and what an owner does day to
day in [docs/admin-guide.md](docs/admin-guide.md).

## Tests, CI and a public repository's hygiene

- **About 1,000 server tests** in over 100 files, and tests in each client. Every test
  uses fakes: CI holds no cloud, chat or model credentials.
- **CI on every push:** ruff; pytest on Python 3.11 and 3.12, and the server's tests on
  Windows; the console's typecheck, tests and build, with a check that the committed build
  matches its source; the Mac, Android, Windows and iPhone apps built and tested; gitleaks
  over the full history. Actions are pinned by commit.
- **Measured evaluations** you can rerun: `ira eval language`, `ira eval devices`,
  `ira eval live`.
- **Guards before a commit:** `detect-secrets` with a reviewed baseline, a private-key
  detector, and two checks of this project's own:
  - a **deny-list** kept *outside* the repository (`~/.config/ira/denylist.txt`): one
    literal or `re:regex` a line. A staged file that matches is refused, and the report
    shows `file:line` with a masked preview, never the match itself;
  - an **identity check** that refuses a commit whose author or committer email is not a
    GitHub no-reply address.
- **Demo data is fictional:** 555-01xx numbers and `example.com` addresses.

## What is not built

- A "Hey Ira" wake word on Android (the Mac has one; iOS does not allow it).
- Voice ID, to tell who is speaking.
- A Docker image.
- Notarization of the Mac app, an installer for Windows, and an App Store release for iPhone.
- End-to-end encryption for Drop: files are encrypted at rest on your server, not between
  devices.
- The live-call latency target of 1.5 seconds.
- The iPhone app has no alerts or biometric approval yet.

## Lessons from running it

Some lessons from running an assistant like this every day are built in:

- **Replay bad tool arguments as `{}`.** Models sometimes emit arguments that are not a
  JSON object. Replaying them as they came makes every provider reject the rest of the
  conversation, so the tool result explains the error and the history carries `{}`.
- **Delete the PIN, don't just ignore it.** A PIN typed into a chat stays in the chat's
  history unless the bot deletes it.
- **Tell the transcriber not to translate.** Speech models asked to "transcribe" will
  sometimes translate or answer instead. The prompt says so plainly, and a vocabulary hint
  fixes names they have never heard.
- **Expect capacity refusals.** Hosted models say "busy" often enough that a fallback chain
  with a short cool-down is the difference between a tool you trust and one you don't.
- **Decode voice notes yourself.** Some speech endpoints accept WAV or MP3 but not the
  OGG/Opus that Telegram sends.
- **A model will write a tool call as text.** Some models put the call in the answer
  instead of the tool channel. The gateway recognises those formats, holds the stream back
  and runs the call.
- **"Done" is not proof.** A model can say it did something when no tool ran. The answer
  is checked against the turn's tool log before it is shown.

## Project

- Docs: [docs/](docs/index.md)
- Changes: [CHANGELOG.md](CHANGELOG.md)
- Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)
- Reporting a vulnerability: [SECURITY.md](SECURITY.md)
- Licence: [MIT](LICENSE)

The Python distribution is `ira-assistant` (the name `ira` is taken on PyPI); the import
name and the command are `ira`.
