# Specialists: one voice, several jobs

Ira stays the one you talk to. With specialists on, each message is answered
by one of her specialists, each with a job of its own:

| Specialist | Answers | Its tools |
| --- | --- | --- |
| **Market analyst** | prices, indices, option chains, technicals, movers | `market_quote`, the desk's data tools (`desk_*`, but not news, runs or the server), `feed_read` kept to the **Market** category |
| **Desk and servers watcher** | the trading desk's runs and status, its alerts, both servers' health and setup | `trading_desk`, `desk_runs`, `desk_data_catalog`, `desk_server_info`, `server_info`, `feed_read` |
| **News desk** | the news | `desk_news`, `news_search`, `web_search`, `video_find` |
| **Personal assistant** | your notes, schedule, tasks, reminders, calendar, the people in your life | notes, reminders and people tools; a calendar connection; a device's calendar, reminders, alarm and timer skills |
| **GitHub watcher** | pull requests, reviews, issues, releases, CI | `feed_read` kept to the **GitHub** category, a GitHub connection's tools |
| **General** | everything else | every tool, exactly as Ira has without specialists |

Every specialist may also switch the mode (`mode_switch`), since every
prompt says how. A tool your server does not have is simply not there.

A specialist is only a few lines of prompt and the list of tools it may call.
It is the same Ira: the same model chain, the same conversation, the same
memory of you, the same voice and reply language. So choosing a specialist can
only narrow what a turn may do, never widen it, and a message the rules cannot
place goes to General, which loses nothing.

## How a message finds its specialist

The [fast path](fast-path.md) answers first, as before: a question it knows
never reaches a model or a specialist. Then, in order:

1. **Words.** Each job has its words, in English, Hinglish and Hindi:
   "nifty", "option chain", "bhav" for the market; "server", "desk", "deploy",
   "सर्वर" for the desk; "news", "khabar" for news; "yaad dilana",
   "schedule", "kaam" for personal; "PR", "CI", "github" for GitHub. A strong
   word counts twice, so "latest nifty price" is the market's even though
   "latest" leans to news. One job clearly ahead takes the message.
2. **What is on screen.** Asked from inside a feed category with no such word
   ("kya hua?"), the category's specialist answers: Market or GitHub.
3. **A follow-up.** A message with no such word that leans on the last one
   ("aur kal ka?", "what about yesterday", "kitna gira?") stays with the
   specialist that answered the last message in this conversation, for up to
   `follow_minutes`. A short message that asks for something done ("YouTube
   on karo") is not a follow-up: it goes to General, so a narrower job never
   stands in its way.
4. **The fast model, only when unsure.** When the words point two ways
   ("server pe nifty ka data aa raha hai?"), or a longer message may or may not
   carry on from the last, the `fast` tier is asked to choose among the
   candidates. It is given the message, the choices and which specialist
   answered last: never your memory, notes, the conversation or a tool's
   result.
5. **General**, for anything else, or when the fast model gives no answer.

A message someone else wrote that you forward on Telegram always goes to
General: their words choose nothing.

## What stays exactly as it was

- **Tiers and the PIN.** A Tier 2 action still waits for your yes, a Tier 3
  action for your PIN; the tier is in code, and a specialist cannot change it.
  A yes or a PIN carries the plan on with the specialist that proposed it.
- **Least privilege, enforced in code.** Only the specialist's tools are
  offered to the model. A call of any other tool, even one the model names
  anyway, never runs, is never proposed, and is recorded as `refused` in
  **What Ira did**. `feed_read` for the Market analyst or the GitHub watcher
  reads only its own category, whatever the model asks for.
- **Read-then-act and untrusted text.** What a tool returns that others wrote
  is still data, and an act after a read still needs your own words, by the
  same rules ([Security](security.md)). Whether an earlier message read
  others' words is judged over all your tools, not only the specialist's.
- **Language and modes.** The reply-language rule (`en_hinglish`: English or
  Hinglish in Latin letters, never Devanagari), the modes and every other
  prompt rule go into every specialist's prompt as before.
- **Memory is Ira's own.** No specialist sends your notes or memory anywhere
  beyond the one model call Ira already makes; routing itself never sends
  them. Note titles and your businesses go only into the prompts of the
  specialists that can read them (Personal and General). Learning stays off
  until you switch it on, as before ([What Ira learns](learning.md)).

## Seeing who answered

The stream's `done` event, and `/v1/ask`'s answer, carry `specialist` (`market`,
`desk`, `news`, `personal`, `github` or `general`) and `specialist_label`. The
server logs `specialist market answers (words)`, saying how it was chosen. The
Ira app says "Answered by Ira's market analyst." under **How Ira got this**;
for General it says nothing. Ira never says it in her answer.

## Switching it on

```yaml
specialists:
  enabled: true          # false, or no block at all: every turn exactly as before
  tier: fast             # asked only when the words are unsure; null: never
  seconds: 4             # how long that choice may take
  follow_minutes: 30     # how long a follow-up stays with the same specialist
  tools:                 # more tools a specialist may call, by name or pattern
    market: [shop_prices]
```

With `enabled: false`, or without the block, nothing of this runs: the
requests to the model, the tools offered and the events are byte for byte what
they were. `tier` names a tier under `models.tiers`; one that is not there is
logged at start and the words alone choose.

## The servers: `server_info` and `desk_server_info`

"Server ka haal batao" or "show me both servers' config" gets both servers'
details from the desk and servers watcher (or from General, with specialists
off): `server_info` for the Ira server, and OpenFNO's `desk_server_info` for
the trading desk's server, when the desk's tools are loaded.

`server_info` reads the Ira server itself, as the user Ira runs as:

- OS and kernel; CPU, memory, swap and disk; uptime and load (from `/proc`);
- the state of `ira@*`, `cloudflared` and `fail2ban` units, and since when
  (`systemctl`, as Ira's own user);
- listening TCP ports, as numbers and process names only, never addresses;
  another user's process stays unnamed;
- Ira's version, the git commit it was installed from (the package's
  `direct_url.json`), Python, and when Ira last restarted;
- pending security updates and whether a reboot is needed, from what Ubuntu's
  update notifier wrote for every user;
- the newest file in each backup folder you name;
- a summary of `ira.yaml`: the model tiers by name, which channels are on,
  whether a feed owner is set, the specialists switch.

It never returns an environment value, a key, a token, a PIN, what `.env`
holds, nor even which variable holds a key; a command it runs gets a plain
environment of its own. It never uses sudo: whatever it cannot read says "not
readable as the ira user", and the rest still comes back. It is offered to
the server's **owners** only, and only when switched on:

```yaml
server_info:
  enabled: true
  units: ["ira@*", "cloudflared*", "fail2ban*"]   # systemd units, by name or pattern
  backups: [/var/backups/ira]                       # folders whose newest file it reports
```

`desk_server_info` lives with the other desk tools in OpenFNO's
`integrations/ira/openfno_desk.py` and reads the desk's read-only data
gateway with the data token Ira already has. What it returns is wrapped as
untrusted text, like the desk's other answers.
