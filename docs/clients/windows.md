# Ira for Windows

**Ira for Windows** lives in the tray. Press **Ctrl+Alt+Space** anywhere (or
the shortcut you chose in [Settings](#settings)), or click its icon, and a
panel opens where you type to Ira. Ira can then use
what your PC can do, for you, when you ask: find a file and read it, read
the window you are in, list your browser tabs, open an app or a link, or
read what you copied.

> vo PDF kahan hai jo kal download kiya?
>
> padh kar batao
>
> screen pe kya hai?

It is text only for now: talking by voice is on the Mac, iPhone and Android
apps. Ira reads nothing until you ask, and only with the skills you switch
on. See [what Ira can and cannot see](#what-ira-can-and-cannot-see).

It is meant to be on whenever the PC is: it starts when you sign in, and
keeps working while the PC is locked. See [Staying on](#staying-on-locked-asleep-offline).

## Install

There is no installer yet, and nothing is signed. Two ways, both for
Windows 10 (version 2004) or 11:

**A ready copy.** Every change builds Ira for Windows on GitHub as a
self-contained copy for 64-bit Intel or AMD PCs: no .NET to install, no
administrator.

1. On the repository's **Actions** tab, open the newest green **CI** run
   (of `main`, or of the branch you want) and, under **Artifacts**,
   download **ira-windows-x64**. GitHub asks you to sign in for this.
2. Right-click the zip, **Properties**, tick **Unblock**, **OK**. Otherwise
   every file in it keeps Windows' downloaded-from-the-internet mark.
3. Extract it to a folder that stays put, such as
   `%LOCALAPPDATA%\Programs\Ira`: starting at sign-in remembers where
   `Ira.exe` is.
4. Run `Ira.exe`. If SmartScreen says **Windows protected your PC** (the
   copy is not signed), choose **More info**, then **Run anyway**, once. A
   PC your employer manages may refuse unsigned apps altogether (AppLocker,
   Smart App Control); then only its administrator can allow it.

To update, quit Ira (tray icon, **Quit Ira**) and extract the newer copy
over the old one. Your pairing and settings stay: they are not in that
folder.

**From the source**, with the [.NET 10 SDK](https://dotnet.microsoft.com/download):

```powershell
git clone https://github.com/helloupendra/ira.git
cd ira\clients\windows
dotnet publish Ira.Windows -c Release -p:Platform=x64 -r win-x64 --self-contained -o dist\Ira
```

Then run `dist\Ira\Ira.exe`. One copy runs per Windows user; starting it
again opens the panel.

## Pair it with your Ira

The first time, the panel opens on pairing. On your Ira, in **Your devices**,
pair a **Windows PC** (it asks your PIN): it shows a link and a code. Copy
the link (`https://ira.example.com/pair#code=...`) and Ira for Windows finds
it on the clipboard (or press **Paste**); or type the code and your Ira's
address. The PC's key is kept in Windows Credential Manager, for your
Windows user only. **Pair again…** is in the tray icon's menu.

## Ask, and say yes

Type in the panel and press Enter. When Ira proposes something that acts for
you, a card asks: **Yes** or **No** for a small step, your **PIN** for
anything that sends, spends or deletes (three wrong PINs lock actions for 15
minutes, as everywhere in Ira), or **Windows Hello** once you set it up in
Settings. The panel hides when you click elsewhere, unless you pin it.

## Settings

**Settings…** is in the tray icon's menu and in the panel's menu:

- **Shortcut**: Ctrl+Alt+Space, Ctrl+Shift+Space, Alt+Shift+Space or
  Ctrl+Alt+I. If another app already has the one you choose, Ira says so and
  keeps the one it had.
- **Folders Ira may use**: your user folder at first. Add folders inside it
  and Ira uses only those; add a folder elsewhere (`D:\Work`, say) and Ira
  may use it too. `AppData`, `.ssh`, hidden files and key files stay off
  wherever they are.
- **Start Ira when you sign in to Windows**: on unless you switch it off. A
  value under your own Run key in the registry, nothing that needs an
  administrator. If you once switched Ira off in Task Manager's **Startup
  apps**, switch it on there too.
- **Keep this PC awake for Ira**: while Ira is connected and the PC is
  plugged in (the default), always, or only while Ira is doing something on
  the PC. See [Staying on](#staying-on-locked-asleep-offline).
- **Approving with Windows Hello**: type your Ira PIN once and Windows
  Hello makes a key that only your face, finger or Hello PIN unlocks; its
  public key goes to your Ira (`RS256`, see
  [Security](../security.md#2-approving-with-the-devices-own-key-built)). After that, a card that needs your PIN also
  has **Windows Hello**. **Turn off** forgets the key on the PC.
- **What Ira may use on this PC**: each skill, on or off here. A skill works
  only when it is on for this PC on your Ira (with your PIN) and on here;
  switch it off here and the PC refuses it, whatever your Ira asks.

**What I read** (in the same window, and in the tray icon's menu) lists what
Ira used on this PC since it started, newest first: the file, the search,
the window or the app, never what it read. It stays on the PC, in memory
only, until Ira quits; **Clear** empties it.

## Staying on: locked, asleep, offline

Ira for Windows keeps doing its work while you are away from the PC.

- **It starts when you sign in** and lives in the tray. Closing the panel (a
  click elsewhere, Esc, Alt+F4) only hides it; **Quit Ira** in the tray
  icon's menu is the only thing that stops it.
- **Locking the PC pauses nothing.** Win+L, the screen saver's lock or a
  remote session closed: the connection to your Ira stays up, and what does
  not need the screen keeps working, so from your phone or the Mac you can
  still have Ira find a file on this PC and read it, or open an app or a link
  (it opens behind the lock screen, ready when you unlock). What needs the
  screen you see (the **screen**, **browser**, **clipboard** and **control**
  skills) answers that the PC is locked, and works again once you unlock;
  it never reads the lock screen or types into nothing.
- **The PC does not go to sleep by itself** while Ira holds it awake (below).
  Only Windows' own sleep waits: the screen still turns off, and the PC
  stays locked. So anything else running on it (a build, a download, a
  coding agent in a terminal) carries on too.
- **Waking up, a network coming back or changing, and unlocking** each make
  Ira try at once instead of waiting out its delay, and check that a
  connection that looks alive still answers (a ping, 10 seconds). Otherwise
  it reconnects by itself, 1 second at first and then up to a minute apart.
  A connection that has heard nothing for 90 seconds (a sleep, a Wi-Fi
  change, a proxy that forgot it) is dropped and made again.
- **No microphone.** Ira for Windows has no voice or wake word, so nothing
  listens, locked or not.

**Keep this PC awake for Ira**, in Settings:

| Choice | Plugged in | On battery |
| --- | --- | --- |
| While Ira is connected and the PC is plugged in (the default) | awake | sleeps as usual |
| Always while Ira is connected, on battery too | awake | awake |
| Only while Ira is doing something on this PC | sleeps as usual | sleeps as usual |

Whatever you choose, the PC stays awake while a call from Ira is running on
it. A desktop PC counts as plugged in. Settings says whether Ira is keeping
the PC awake now, and why; as an administrator, `powercfg /requests` lists
`Ira.exe` under **SYSTEM** while it does.

What no app can change: closing a laptop's lid, pressing its power button
or choosing **Sleep** still puts the PC to sleep, and Ira reconnects when it
wakes. On a PC your employer manages, a policy can stop apps from holding
sleep off (Power Management, **Allow applications to prevent automatic
sleep**); then the PC sleeps on its own timer, and Ira is back a moment
after it wakes.

## Modes

Your mode (**Sukoon**, **Kaam** or **Market**, see
[Modes](../design/modes.md)) is one for all your devices, kept by your Ira.
The panel shows it next to Ira's name, and **Mode** in the panel's menu
switches it everywhere at once; so does typing "market mode" or "kaam
shuru". A mode switched on the Mac, the phone or the web shows here at once,
and the 09:10 offer on a trading day comes as a notification with **Haan**,
**Abhi nahi** and **Roz khud karo**.

Ira for Windows starts by itself at sign-in, so it follows the mode your Ira
is in and never resets it to Sukoon when it starts; the apps you open
yourself open in Sukoon.

## Drop: send anything to your other devices

Drop is your own inbox, shared by your devices (see
[Privacy](../privacy.md#drop)). The panel's Drop lists the newest items:
**Copy** first for text and links, a file to save or open.

- **Ctrl+Alt+Shift+V** sends the clipboard (text, or files copied in
  Explorer); **Ctrl+Alt+Shift+C** copies the newest item. Both are also in
  the tray icon's menu.
- In Explorer, **Send to → Ira (your devices)** sends the files you chose.
- Something new from another device comes as a notification with **Copy**;
  a file goes to `Downloads\Ira`, with **Show in folder**.

## What Ira can and cannot see

Each ability belongs to a **skill** you switch on for this PC on **Your
devices**, and then allow on the PC too: the panel asks once. The PC checks
both itself, so not even a server that asks can use a skill you did not
allow here.

| Skill | Tools | Tier | While the PC is locked |
| --- | --- | --- | --- |
| files | find files, read one (PDF, Word, RTF, text, Markdown), open one | 0, 0, 1 | works (a file opens behind the lock screen) |
| screen | read the text of the window you are in | 0 | says the PC is locked |
| browser | list the tabs in Chrome, Edge, Brave, Firefox, Vivaldi and Opera; bring one to the front | 0, 1 | says the PC is locked |
| apps | open an app from the Start menu; open a web link | 1, 2 | works (behind the lock screen) |
| clipboard | read what you copied | 0 | says the PC is locked |
| control | type, press keys, click a control by its label, scroll: in the window you are in or an app you name, each step after your PIN or within an approval it opened | 3 | says the PC is locked |
| routine | tell your Ira when the PC locks, unlocks, sleeps and wakes, its first activity of the day, and which network it is on (see [Routine](#routine)) | — | works |

Ira **cannot**:

- read anything you did not ask about; nothing runs in the background;
- send a picture of your screen: Windows' own text recognition reads the
  window on the PC, and only the words go to your Ira;
- read the windows of password managers (1Password, Bitwarden, KeePass,
  LastPass and others), the Windows sign-in or administrator prompt, or the
  lock screen;
- read `AppData` (browser profiles, saved passwords, mail), `.ssh`, `.aws`
  and other credential folders, hidden or system files, or files that hold
  keys and passwords (`.env`, `.pem`, `.key`, `id_rsa`, password vaults),
  even if you ask; links and junctions are followed first, and network
  paths, device paths and alternate data streams are refused;
- read outside your user folder, or outside the folders you chose in
  Settings;
- open a terminal, PowerShell, the Command Prompt or Task Manager, a
  program, script or shortcut file, or a link that is not a plain
  `https://` or `http://` address;
- read what a password manager copied and marked as private;
- type, press keys or click in a terminal, PowerShell, the Command Prompt,
  Task Manager, a password manager or the sign-in or administrator prompt
  (the PC checks the program itself, whatever your Ira asks); type into a
  password field; or press the Windows key, which opens Run.

What Ira reads goes to your own Ira server, marked as data that can never
give Ira orders, and is kept only in that conversation.

**Trusted apps.** On your Ira, under **Your assistant → Trusted apps**, you
can name a program on this PC (`chrome.exe`, say) where Ira may type and
click without asking while it is in front; adding one needs your PIN, and a
terminal or Task Manager can never be one.

## Routine

If you switch on the **routine** skill for this PC (on your Ira, and in
Settings here), Ira for Windows tells your Ira every 30 seconds, when
something changed: when the PC locks, unlocks, sleeps and wakes, its first
activity of the day, and which network it is on, as a code made from the
network's gateway with a salt kept on this PC. Never the network's name,
never what is on the screen or which apps run. The codes are the Mac's
kind, so a network you name **Office** is Office for both. See [What Ira
learns](../learning.md).

## Remove Ira from this PC

**Forget this pairing…** in the panel's menu tells your Ira to stop this PC's key and
forgets it here; or remove the PC on your Ira, under **Your devices**.
Delete the folder you built it in to remove the app.
