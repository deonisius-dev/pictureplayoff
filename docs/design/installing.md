# Installing, starting and stopping

What the installers ask, how an installed copy runs, and how the game stops. How they're built is in [installers/README.md](../../installers/README.md). The code wins over this page.

## What the Windows installer asks

Checked on 2026-12-24 against Microsoft's setup guidelines and its requirements for desktop apps.

- **Who it's for.** **Just me** is the default, because it needs no administrator. **Everyone who uses this computer** asks Windows for one at that point, not at the start: most people never see that question. It has one more advantage, which the page says: only an administrator can add a firewall rule, so phones can join without Windows asking first.
- **Which folder or drive.** It checks the folder before it copies anything. In a folder with other files, the game gets a PicturePlayoff folder of its own, also in a silent install: uninstalling removes the program's folders whole, so nothing of the person's may ever be in them. A folder Windows won't let it write to (Program Files, without an administrator) is refused with the reason. Before, copying failed halfway.
- **An update asks neither again**, but its folder page still lets people move the program. The old copy is removed afterwards; it used to stay behind, with nothing in Settings → Apps to remove it.
- **A desktop shortcut** is offered on the last page. An update leaves the desktop as it is.
- **Old files are put aside, not deleted**, until the new ones are in place, so an update that fails brings the old version back.
- **When someone else's password was needed**, the installer runs as that person. So it doesn't offer to start the game (it would be theirs), and the uninstaller doesn't offer to delete any games.
- **What it doesn't ask:** whether to start with Windows (a party game shouldn't), and where the games go (they stay in the person's own folder, and [can be moved](../CONFIGURATION.md#your-data)).
- **Both installers speak the game's languages.** A text missing in one of them stops the Windows build.

An installer that can run as an administrator has to be built with NSIS 3.12 or newer: older ones have known security holes there. `build.py` checks.

The installer's flows, including files that can't be written, a running game and a declined administrator, were run on 2026-12-24 in a simulator of NSIS's instructions, before it had been on a real Windows. That found two ways it would have deleted a person's own files. `installers/windows/check.ps1` runs the main ones for real.

A Mac has its own way, and the `.pkg` keeps to it: for everyone or only for me, always in Applications, and anyone can move the app afterwards. macOS asks to close a running copy (`must-close`).

## A window, not a terminal

Until December 2026 an installed copy opened a console or Terminal window, which looked broken or alarming to people who don't use one. Now:

- **The window says one thing: how to join**, with the address and QR code. Closing it stops the game, as the old one did, so there's nothing new to learn. It asks first only while a game is being played.
- **Why not an icon by the clock?** Windows 11 hides those by default, and then nobody finds how to stop the game.
- **Windows calls it PicturePlayoff, not Python**, in the firewall's question and Task Manager. `installers/windows_program.py` puts the game's name and icon into a copy of `pythonw.exe` without touching its code.
- **Two windows, one design.** Python's Tk draws the one on Windows (3 MB, no new dependency). On a Mac, a Tk program is called Python in the Dock and the menu bar, so the app is a small native one; it was a compiled program already, for signing.
- **If Tk can't draw a window**, the game runs in a console after all.

## Stopping

Measured on 2026-12-24 on a Mac, from asking to the process being gone:

| Stopped by | Before | Now |
| --- | --- | --- |
| Ctrl+C, nothing going on | 0.2 s | 0.2 s |
| any way, with a page open | 3.1 s | 0.2 s |
| Ctrl+C while the AI paints | over 20 s, up to minutes | 0.2 s |
| closing the Terminal window | at once, cut off in the middle | 0.2 s, properly |

- **Open pages held it up:** their live connections never end by themselves, so the server waited for them. Now it tells them first. The pages used to look frozen; now they say what happened.
- **So did AI calls:** Python waits for the threads they run in, and a call can't be interrupted. `WorkerThreads` doesn't wait, and `serving.leave` ends the process once everything is saved.
- **The Mac app never leaves a server behind.** The server stops when its stdin closes, which happens even when the app is forced to quit.

## Hearing about a new version

The home page says when a newer version is out, on the computer running the game (`updates.py`). Until 2026-12-25 that was easy to miss: the first check waited 20 seconds, and a page that was open already, like the one that opens with the game, never heard the answer.

- **The check starts with the game.** It doesn't slow the start: 319 ms with it and 316 ms without, on a Mac. GitHub answers about 0.1 s later, so the note is usually there when the page opens, and nothing moves.
- **A later answer comes over the page's live connection:** a slow one, or the daily check's. Someone typing their name can go on typing while the note appears above it.
- **A check that fails is tried again after 5 minutes,** not a day later: a laptop that just woke up may still be joining the Wi-Fi.

## Finding a port

Two things went wrong when another program had the port (found on 2026-12-24; `pick_port` and `port_free` in `instances.py`):

- **On Windows, the game could choose it and fail to start:** with `SO_REUSEADDR`, Windows lets two programs share a port. `port_free` doesn't ask for that there. (From the code and Microsoft's documentation, not seen on a PC.)
- **On a Mac, the browser could show the other program:** one that only listens to this computer leaves the port free for everyone else, so players got the game and the host didn't. A port where anything answers now counts as taken.
