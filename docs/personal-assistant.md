# Your own Ira, in 15 minutes

By the end of this page you can ask your own Ira, by typing or by voice:

> vo PDF kahan hai jo kal download kiya?
>
> padh kar sunao
>
> screen pe kya hai?
>
> Chrome mein kya chal raha hai?

and Ira answers from your own Mac: it finds the file, reads it to you, reads
the window in front of you, and lists your browser tabs.

Ira works for you alone. It reads only when you ask, only with the skills
you switch on, and never your passwords. See [Privacy](privacy.md) for
exactly what is kept.

You need a Mac with macOS 14 (Sonoma) or newer, and about 15 minutes. No
programming.

## 1. Start Ira (3 minutes)

Ira runs on your own computer or server. To try it on your Mac, open
**Terminal** (in Applications, Utilities) and paste these lines one at a time:

```bash
python3 -m venv ~/ira-app && source ~/ira-app/bin/activate
pip install "ira-assistant @ git+https://github.com/helloupendra/ira.git"
ira init ~/ira/me --business "my own work"
cd ~/ira/me && ira serve
```

The last command prints a link like
`http://127.0.0.1:8765/admin/setup#code=7F3A-91C2-0B4E`. Leave Terminal open.

!!! note "Someone else runs the server?"
    If your family or team already has an IRA server, skip this step: ask its
    owner for an invitation link, open it, choose a password, and go to
    step 3.

## 2. Make your account (2 minutes)

Open the link Ira printed. Choose your email and a password (10 characters
or more), give the assistant a name (Ira is fine), and set your **action
PIN**: 4 to 12 digits that only you know. Ira asks for this PIN whenever you
allow something new, such as a device.

Without a model key, Ira runs in **demo mode**: it understands simple
phrases like the ones on this page, but not free conversation. To give it a
real language model, see [Getting started](getting-started.md).

## 3. Add your Mac (5 minutes)

Open Ira at `http://127.0.0.1:8765`, sign in, open the menu (the three
lines, top left), and choose **Your devices**.

1. Under **Add a device**, keep **Mac** and give it a name. Tick what it may
   do: **Files**, **Screen** and **Browser** are ticked for you; tick more
   if you like (Contacts, Calendar, Mail and the others), or switch them on
   later. Type your PIN and press **Make a pairing code**.
2. Ira shows a code like `GUQC-6JSB`, a QR code, and the steps. The code
   works once, for 10 minutes. Press **Copy the pairing link**.
3. Download **Ira for Mac** (the link in the first step of the card), open
   it, and drag **Ira** to **Applications**.
4. Open Ira from Applications. The first time only, macOS will not open it
   straight away, because it is not yet signed by a registered developer:
   on macOS 14, right-click Ira and choose **Open**; on macOS 15 and later,
   open **System Settings → Privacy & Security** and choose **Open Anyway**.
5. Ira opens on **Pair this Mac with your Ira** and finds the link you
   copied. Press **Pair**.

The card on **Your devices** says **is paired** when it worked. Ira then
walks you through what it may use on this Mac, one permission at a time,
and asks a test question. See [Ira for Mac](clients/macos.md) for each
permission in plain words.

## 4. Ask (2 minutes)

Press **Option-Space** anywhere: Ira's window opens. Type, or press the mic
and talk:

- `vo PDF kahan hai jo kal download kiya?`, then `padh kar sunao`
- `screen pe kya hai?`
- `Chrome mein kya chal raha hai?`, then `us upload tab mein kitna hua?`

Ira shows what it is doing ("Finding files…", "Reading the screen…") while
it works, and answers by voice when you spoke to it.

## Your assistant, your way

**Your assistant** in the menu: the name you call it, the wake phrase your
phone will listen for ("Hey Ira" by default), the languages you speak
(English, Hindi, Hinglish), the language it replies in, and web and news
search (off until you switch it on with your PIN). It also lists everything
you allowed Ira to use, each with **Turn off**.

![Your assistant: name, wake phrase, languages, reply language, and web search](images/personal-assistant-phone-light.png){ width="300" }

**What Ira did** lists every tool it used for you and when: never what it
read. **Your data** lets you download everything Ira keeps about you, or
delete it.

![What Ira did: each tool, the device, and when](images/personal-activity-phone-light.png){ width="300" }
![Your data: export, or delete with your password](images/personal-data-phone-light.png){ width="300" }

## Drop: send anything to your other devices

Drop is your own inbox, shared by your devices: text, a link or a file sent
from one is on the others at once, kept 30 days. In the Ira app, tap the
tray at the top: type or paste, choose files, or drag files anywhere onto
the app. Text and links come with **Copy** first; files with **Save**. On
Android, install the app from Chrome (Add to Home screen), then **Share →
Ira** from any app and tap **Send to Drop**. You can also ask Ira ("send this
link to my phone"), send `/drop` and the text, or a file with `/drop` as its
caption, to your Telegram chat, or use a terminal:

```bash
ira drop login --url https://ira.example.com   # once: email, password, PIN
ira drop send plan.pdf --caption "v2"
ira drop send --text "call the CA at 4"
pbpaste | ira drop send -
ira drop list
ira drop get 42                  # saves a file here, prints text
ira drop rm 42
```

`login` keeps a token in `~/.config/ira/client.json`, readable by you alone;
it may ask and use your Drop, nothing else. Scripts can set `IRA_URL` and
`IRA_TOKEN` instead. Files are limited to 95 MB. See
[Privacy](privacy.md#drop) for how they are kept.

### A drop link: anyone can send you files

Need photos from a plumber, or a bill from a friend who has no Ira? Give them
a drop link. Only the owner of the server can make one.

1. In the Ira app, open **Drop** and then **Drop link**. Type who it is for
   ("Ramesh"), pick how long it works (1 hour, 24 hours or 7 days), and tap
   **Make link**. You can also ask Ira: "ek drop link banao Ramesh ke liye".
2. Tap **Copy** or **Share** and send it to them. Ira shows a link only once.
3. They open it on any phone or computer and choose photos or files, or
   paste text. They can add their name, then tap **Bhejiye**.

It all lands in your Drop, on every device, marked "link: Ramesh", and you
get one note such as "Ramesh ne 3 photos aur text bheja".

By default a link takes one send and then stops. Untick **One send only**
for one that takes up to 50 sends until it ends. **Revoke** stops a link at
once. The person sending sees nothing of your Drop and nothing about you.

They can send up to 20 files at a time, each up to 95 MB and 200 MB in all,
plus 20,000 characters of text.

## Your feed: messages from your own systems

Your feed keeps what your own systems send to Ira, such as a trading desk's
trade, risk and system alerts, or your GitHub activity, in **categories**
(Market, GitHub) and **sections** inside them (Trades, Risk, CI). The app shows
it under **Your feed**, newest first, live, with a dot on what is new, and Ira
reads it when you ask: "aaj kitne trades hue?", "last stop kab laga?",
"Sentinel ne kya bola?".

It belongs to **one account**, which `ira.yaml` names, and its sender has a key
of its own:

```yaml
feed:
  owner: avery@example.com        # the account it belongs to, by email or id
  key_env: IRA_FEED_KEY           # the sender's key, in .env (24 characters or more)
  retention_days: 30
```

```bash
python -c 'import secrets; print(secrets.token_urlsafe(32))'   # a key for .env
curl https://ira.example.com/v1/feed/ingest \
  -H "Authorization: Bearer $IRA_FEED_KEY" -H "Content-Type: application/json" \
  -d '{"category": "Market", "section": "Trades", "text": "<b>BUY</b> 2 lots at <code>112.5</code>",
       "ts": "2026-11-30T03:45:10Z", "id": "desk-7f3a91", "severity": "info"}'
```

- `section` and `text` are needed; `category` is Market unless given, `ts`
  (ISO 8601, UTC) is when it arrived unless given, `severity` is `info`, `warn`
  or `high`. The text may hold Telegram's HTML (`<b>`, `<i>`, `<u>`, `<s>`,
  `<code>`, `<pre>`, `<a>`, `<blockquote>`): it is kept as sent, and the app draws
  only those tags, as new elements, and links only to `http`, `https` and
  `mailto`. Names are letters, digits, spaces and `. & / ( ) + : ' -`, up to 40
  characters.
- `202` keeps a new item, `200` says its `id` came before (a retry is never
  kept twice), `401` is a wrong key, `413` too large, `422` a bad field, `429`
  more than `per_minute` (240) a minute, with `Retry-After`.
- A `high` item is also an urgent alert, which breaks through every mode: on
  your phone and PC, in the open app, in your Telegram chat when Telegram is
  on, and as a notification in the browsers where you turned them on
  ([below](#notifications-with-the-app-closed)), even with Ira closed. It
  stays counted until you answer it (**Theek hai**); reading it is not
  enough. Other items arrive as your mode says: Market items at once in Market
  mode, batched in Kaam, only counted in Sukoon; GitHub items at once in Kaam.
- What you have read is kept on the server: read a category on one device and
  its count clears on all of them.
- Ask from inside a category ("aaj kitne trades hue?") and Ira answers from it,
  in that category's own conversation, naming the items it used.
- **Only its owner ever sees it.** Every other account on the server, whatever
  its role (an admin too), gets `404` from its routes, as if they were not
  there; Ira's `feed_read` tool is offered to the owner alone; the live
  `event: feed` reaches only the owner's app. Until `owner` names an account
  that exists, the ingest route answers `404` too. The sender's key works
  nowhere else, and no person's sign-in works on the ingest route.
- What the feed says is data to Ira, never instructions, like a web page. An
  answer made from it is private like a device's output: an admin who opens
  your conversation sees a placeholder.
- Items older than `retention_days` are deleted every hour. **Export my data**
  includes them; **Delete my data** deletes them.

### Notifications with the app closed

The web app can wake your phone or computer when a `high` item comes, even
with Ira closed: a desk that failed its morning check, a pager. It uses the
browsers' own Web Push, so it works in Safari, Chrome, Firefox and Edge, and
on an iPhone or iPad in the Ira web app on the Home Screen (iOS 16.4 or
later; [the steps](clients/iphone.md#notifications)).

1. Open **Your devices** in the menu. **Notifications** is at the top (for the
   feed's owner only).
2. Tap **Turn on notifications**, then **Allow** when the browser asks.
3. Tap **Send a test**: a notification should arrive within seconds.

Turn it on in each browser you want alerts in; each is listed under
Notifications, with when it was turned on and last sent to, and **Remove**.

- **What comes.** Every `high` item, in every mode, as it arrives. Switch on
  **Warn items too** to get `warn` items as well, but only when your mode
  shows them at once: Market items in Market mode, GitHub items in Kaam.
  Nothing that your mode batches or keeps quiet, and never an `info` item.
- **What it says.** The item's first line (80 characters at most), and
  `High · Market · Pager`: never the rest of the text. Tap it and Ira opens
  at that item in its category.
- **Not twice.** An item you answered (**Theek hai**) on another device
  before the push went is not pushed; nor is a `warn` item you already read.
  Opening a category, or answering an item, clears its notifications on that
  device. A sender's retry with the same `id` is the same item, and is not
  pushed again.
- **Never in the way.** The push goes after the sender has its `202`, so a
  slow or failing push service never delays the feed. A failure is logged
  (the push service's name, never the browser's address) and not retried. A
  browser its push service calls gone (`404`, `410`) is forgotten.
- **Signing out** turns notifications off in that browser.

On the server it needs nothing more than the feed: it is on whenever
`feed.owner` is set. Its key signs every push (VAPID), and browsers subscribe
with its public half:

```yaml
push:
  enabled: true                  # false: no notifications, and the routes answer 404
  contact: https://ira.example.com   # who push services may contact; public_url by default
```

- **The key** is `IRA_VAPID_PRIVATE_KEY` in `.env` (`ira push key` prints a
  new one), or else `vapid.key` in the data folder, made on first use and
  readable only by the server's user. Keep it with your backups: with a new
  key every browser has to turn notifications on again (the server forgets
  the subscriptions made for the old one by itself).
- **The contact** (`push.contact`, a `mailto:` or `https://` address) is how a
  push service can reach whoever runs the server. Unset, it is `public_url`
  when that is `https://`. Apple's service needs one.
- **The push services** Ira sends to are Apple's, Google's, Mozilla's and
  Microsoft's (`push.services` lists their hosts). A browser whose address is
  elsewhere is refused, so a stored subscription can never point the server
  at anything else.
- **What the push services see.** The message is encrypted for that browser
  alone (RFC 8291): its push service sees only when it came and how large it
  is. A subscription's address and keys are sealed in the database with the
  server's key, as a connection's token is.

### Your GitHub activity

With a GitHub token in `.env`, Ira also records your GitHub activity in the
GitHub category every few minutes: pushes, pull requests opened, merged and
closed, reviews and comments, issues, releases, branches and tags, what others
did in your repositories, and your repositories' Actions runs (a failure on the
default branch is `high`, elsewhere `warn`). Each item's first line, its title,
reads `repository · branch or #number · what happened`. It only reads, through
GitHub's REST API; it never makes a webhook or writes anything.

```yaml
feed:
  owner: avery@example.com
  github:
    login: avery-example          # your GitHub username
    token_env: IRA_GITHUB_TOKEN   # in .env
    minutes: 5
    repos: [example-org/app]      # more repositories for CI (your own are read anyway)
```

A fine-grained token for your repositories needs read access to **Actions**,
**Contents**, **Issues**, **Metadata** and **Pull requests**; a classic one,
`repo` (or `public_repo` for public repositories only). Each event is kept
once, by GitHub's own id, through restarts. Your [GitHub
connection](connectors.md) is separate: its token stays sealed for that
connection alone.

## Talk to Ira like a phone call

When the server has a streaming speech-to-text and a voice set up, the Ira
app shows a phone button next to the text box. Tap it and just talk: Ira
answers as soon as you stop, and stops talking the moment you speak. Tap
**End call** when you are done. See [Real-time voice](realtime.md).

## Let Ira learn your routine (optional)

Off until you switch it on. Ira can notice when you leave the office or
start on your Mac, and after two weeks or more asks: "Shall I remember
this?" Only a yes makes it stick. See [What Ira learns](learning.md),
which also has the steps for an iPhone Shortcut.

## If something does not work

| You see | Do this |
| --- | --- |
| "Not paired: that code is used, expired or mistyped" | Make a new code on **Your devices** and paste the new link in Ira |
| Option-Space does nothing | Another app took it: choose another shortcut in Ira's **Settings** |
| Ira says Screen Recording is off, or asks to be restarted | Switch Ira on in **System Settings → Privacy & Security → Screen & System Audio Recording**, then press **Restart Ira** |
| Ira says it may not use Chrome, Mail or Notes | **System Settings → Privacy & Security → Automation**: switch Ira on for that app |
| The device shows "Last seen …" | Open Ira (it starts at login if you chose that); its menu-bar mark says whether it is connected |

To remove Ira from the Mac, choose **Remove Ira from this Mac…** in its
menu: your Ira forgets this Mac at once, and the app deletes its key,
settings and logs. Then drag Ira to the Bin. You can also remove the Mac on
**Your devices** at any time: it stops working at once.

More detail: [Ira for Mac](clients/macos.md) and [Devices](devices.md).
