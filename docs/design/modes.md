# Modes: Market, Kaam, Sukoon

One Ira — the same brain, memory, conversations, tasks and devices — in three moods.
A mode changes only three things: how Ira **looks**, how it **talks**, and how **alerts**
reach the person. Nothing a mode does can skip an approval.

| Mode | For | Looks | Talks | Alerts |
|---|---|---|---|---|
| **Market** | trading hours, when speed matters | a ring of light with readings pinned around it | numbers first, one line ("NIFTY 25,714 · +0.42% · run +₹3,200") | at once, spoken, barge-in always on |
| **Kaam** | work: tasks, servers, deploys | panes: voice, tasks, plan, log; the five-bar mark is the level meter | shows more, says less; approvals as y / n | batched, except urgent ones |
| **Sukoon** | the rest of the day (default) | one soft pearl and large words | calm and conversational | only what matters |

The approved designs are kept outside this repository (round 1: four directions;
round 2: the mode system and the switch animation).

## How the mode changes

Highest priority first:

1. **The person's voice or text.** "Ira, market mode" / "trading mode" / "market shuru";
   "Ira, let's start work" / "kaam shuru" / "work mode"; "Ira, sukoon" / "normal mode" /
   "bas". English, Hindi and Hinglish. Recognised before the model is called, so switching
   is instant and costs nothing.
2. **By hand.** The switcher on each client; on the Mac a menu and shortcuts.
3. **Context, as a suggestion.** At 09:10 IST on a trading day: "Market khulne wala hai.
   Market mode on karun?" — Haan / Abhi nahi / Roz khud karo. "Roz khud karo" turns the
   suggestion into a daily switch (`PUT /v1/me/mode/daily`): Market comes on by itself at
   09:10 until the 15:30 close, unless the person is in Kaam, where it only offers. After the
   close, a Market mode the person chose offers to step back to the mode before it. A trading
   day is one the market feed says opens (`preopen` or `open` at 09:10): no feed, no offer.
   The offer is a `mode_suggestion` frame to the devices (`event: mode_suggestion` on the
   web app): `{"type": "mode_suggestion", "mode": "market", "text": "...", "daily": true}`,
   `daily` saying whether to show "Roz khud karo". `src/ira/marketday.py`.

## Rules no mode breaks

- **Ira always opens in Sukoon.** Opening a client starts it calm, whatever mode it was
  closed in; it tells the server so (`PUT /v1/me/mode` with `sukoon`). Market and Kaam last
  until the person changes them or closes the client. Ira for Windows, which Windows starts
  at sign-in rather than the person, follows the mode instead (see Clients).
- The person's own choice sticks: context never overrides it.
- Urgent alerts (a stop hit, a server down) reach the person in every mode.
- Approvals for money, trades, pushes and deploys appear in every mode and are never
  skipped; Market only makes the "yes" a single tap or word.
- One Ira: switching never loses a conversation, a task or a pending approval.

## Server

- `src/ira/modes.py`: the three modes, the phrases that switch them, each mode's lines
  for the system prompt and its alert policy. Pure; tested on its own.
- State per person with their other settings (`user_settings`, key `mode`): the mode, who
  set it (`voice`, `hand`, `context`, `default`), when, and until when a context mode lasts.
- `GET /v1/me/mode` and `PUT /v1/me/mode`; a `mode` frame on the device WebSocket and
  `event: mode` on the web app's event stream, so every paired device and the web app change
  together (not the device that made the change: it already has). A reply that switched the
  mode says so in `mode` on its `done` event, so the client that asked switches at once.
  Telegram answers in the new mode.
- `GET /v1/me/market`: Market mode's prices, from the read-only feed set in `market` in
  ira.yaml (its key in .env), passed to the clients as the feed sent them and cached for a
  few seconds, so many clients polling cost the feed one request.
- The assistant: a switch phrase is answered without a model call ("Market mode on.");
  otherwise the mode's lines join the system prompt, after the language rule.
- Alerts pass through the mode's policy: `urgent` always goes now; Kaam batches the rest;
  Sukoon drops what is only informational.

## Clients

- **Web, Android, macOS:** one mark that changes shape between modes — the pearl, the
  ring, the five bars — in about 900 ms, with a 220 ms cross-fade under reduced motion.
  The switcher at the foot of every screen; the context suggestion as a card.
- **Market** reads prices from OpenFNO's read-only widget feed (`/api/widget/quotes`)
  with its own device key.
- **Windows** (text only, no looks): the mode's name in the panel's header, a Mode menu
  that switches it (`PUT /v1/me/mode`), the `mode` frame and an answer's `done` followed at
  once, `GET /v1/me/mode` after each connection, and the suggestion as a notification with
  Haan, Abhi nahi and Roz khud karo. It starts by itself at sign-in and stays on, so it
  follows the person's mode and never resets it to Sukoon when it starts: the rule that a
  client opens in Sukoon is for the apps the person opens.

## Order of work

1. Server: modes, state, API, device event, prompt lines, alert policy, tests.
2. Web app: the three looks and the switch, so every device can be tried at once.
3. Android, then macOS.
4. Market data and the 09:10 suggestion.
