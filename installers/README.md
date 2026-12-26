# Installers

This folder builds the two files players download:

| File | For | What it does |
| --- | --- | --- |
| `PicturePlayoff-<version>-Windows-Setup.exe` | Windows 10 and 11 (64-bit) | Asks who it's for (just me, with no administrator, or everyone who uses the computer) and which folder or drive it goes to. Adds a Start menu shortcut (and, if ticked, one on the desktop) and an entry in Settings → Apps, with an uninstaller. |
| `PicturePlayoff-<version>-macOS.pkg` | macOS 11 or newer, Apple silicon and Intel | Installs `PicturePlayoff.app` in Applications (or, with "Install for me only", in `~/Applications`). |

Both speak the game's six languages, following the computer's, and carry their own Python, so the computer they're installed on needs nothing else. [docs/design/installing.md](../docs/design/installing.md) says why they ask what they ask. Players who run from the source code, Linux or Docker keep using `start.sh`, `start.bat` or `docker compose` (see the main README).

## Build them

Use the project's `.venv` Python: the build needs pip and Pillow, which it already has.

```bash
.venv/bin/python installers/build.py            # every installer this computer can build
.venv/bin/python installers/build.py windows    # just the Windows one
.venv/bin/python installers/build.py macos      # just the Mac one
```

The files land in `dist/`, with a `SHA256SUMS.txt`. In a release, their names carry no version (`PicturePlayoff-Windows-Setup.exe`, `PicturePlayoff-macOS.pkg`), so links to the latest ones never change. A build takes under a minute once the downloads are cached in `build/cache`.

- **Windows installer:** needs NSIS's `makensis`, 3.12 or newer. It builds on a Mac (`brew install makensis`), on Windows (the installer from [nsis.sourceforge.io](https://nsis.sourceforge.io)) or on Linux (`sudo apt install nsis`, if your version of it is new enough). Older ones have security holes when an installer runs as an administrator, so the build refuses them.
- **Mac installer:** needs a Mac with Xcode's command line tools (`xcode-select --install`).

Check what you built: `installers/smoke_test.py` starts the game inside an installer, plays a demo round with three players, and starts and stops the app itself.

```bash
.venv/bin/python installers/smoke_test.py dist/PicturePlayoff-1.2.0-macOS.pkg
```

On an Apple silicon Mac with Rosetta, it tests the Intel half of the app as well. On a Windows computer without PicturePlayoff, one script does it all: it installs the game, plays, updates it while it runs, moves it to another folder and uninstalls it, and as an administrator does it again for everyone:

```powershell
powershell -ExecutionPolicy Bypass -File installers\windows\check.ps1 dist\PicturePlayoff-1.2.0-Windows-Setup.exe
```

That script answers no questions, so click through the installer once too, in a language other than English if you can.

## Release a new version

1. Raise `__version__` in `pictureplayoff/__init__.py` (a plain `1.2.0`). It's the only place the version is written; `pyproject.toml` reads it from there.
2. Commit, then tag and push: `git tag v1.2.0 && git push origin main v1.2.0`.
3. The **Installers** workflow (`.github/workflows/installers.yml`) runs the tests, builds both installers, runs the checks above on a Windows machine and on a Mac, and makes a draft of a GitHub release with both files and their checksums. The release text comes from `installers/release-notes.md`, followed by GitHub's list of changes.
4. The workflow has no Apple certificate, so its Mac installer isn't signed. Replace it with one built and [signed](#signing-optional) on your Mac, then publish the release:

   ```bash
   .venv/bin/python installers/build.py macos   # with the three signing variables set
   .venv/bin/python installers/smoke_test.py dist/PicturePlayoff-1.2.0-macOS.pkg
   mkdir -p dist/release && cd dist/release
   cp ../PicturePlayoff-1.2.0-macOS.pkg PicturePlayoff-macOS.pkg
   gh release download v1.2.0 --pattern '*-Windows-Setup.exe' --clobber
   shasum -a 256 PicturePlayoff-Windows-Setup.exe PicturePlayoff-macOS.pkg > PicturePlayoff-1.2.0-SHA256SUMS.txt
   gh release upload v1.2.0 PicturePlayoff-macOS.pkg PicturePlayoff-1.2.0-SHA256SUMS.txt --clobber
   gh release edit v1.2.0 --draft=false
   ```

To try the workflow without publishing, run it by hand from the Actions tab: the tested installers appear as downloadable artifacts. An unsigned build has neither your account name nor your folders in it. A signed one shows the name on your certificate to anyone who looks.

## How updates reach players

- **The update check.** `pictureplayoff/updates.py` asks GitHub for the latest release of `RELEASES_REPOSITORY` (in `pictureplayoff/config.py`, as `owner/name`) when the game starts, and once a day while it runs. When it's newer, the host computer's home page says so, also when it's open already, and Settings → About offers the download for that computer: the `-Windows-Setup.exe` or `-macOS.pkg` file of the release. The request carries nothing about the games or the players, and **Check for updates** in Settings → About (or `PICTUREPLAYOFF_UPDATE_CHECK=0`) turns it off. With `RELEASES_REPOSITORY` empty, there is no check at all. A fork sets its own repository there.
- **Updating.** Players run the new installer. It closes a running game first (a Mac asks to), replaces the program and never touches their data. On Windows, the old version comes back if something goes wrong.
- **Their data stays outside the program**, so updates and uninstalling leave it alone:
  - Windows: `%APPDATA%\PicturePlayoff` (the uninstaller has a box to delete it too, not ticked)
  - Mac: `~/Library/Application Support/PicturePlayoff`
  - A `.env` file there works like the one next to `start.sh`, for example `PICTUREPLAYOFF_PORT=9000`.

Settings → About shows the data folder, the version and how this copy was installed.

## What's inside

```
installers/
  build.py           builds the installers (read its top for the Python version it bundles)
  smoke_test.py      starts a built installer's game, plays a demo round, and starts and stops the app
  windows_program.py makes PicturePlayoff.exe from the bundled Python's pythonw.exe
  release-notes.md   the start of every GitHub release's text
  windows/
    installer.nsi    the Windows installer (NSIS)
    strings.nsh      what it says, in every language
    check.ps1        installs, updates, moves and uninstalls it on a Windows computer
  macos/
    PicturePlayoff.m the app: its window, its menus, and the game server it runs
    start-server.sh  runs the game in Terminal instead, to see what it's doing
    Info.plist       the app's description for macOS
    distribution.xml the installer's pages and options
    resources/       the installer's welcome and closing pages, in every language
    entitlements.plist  only used when signing (see below)
```

Both installers hold the same three things:

- **Python** from [python-build-standalone](https://github.com/astral-sh/python-build-standalone): a complete CPython that runs from any folder. The build checks each download against the SHA-256 in `build.py` and removes what the game never uses (IDLE, pip, headers, test modules, and on a Mac the Tk toolkit).
- **The packages in `requirements.txt`**, installed by pip for the target computer (`--platform`), whatever computer runs the build. pip judges `; sys_platform == "win32"`-style conditions for the build computer, so `build.py` adds anything the target alone needs.
- **The `pictureplayoff` package** in an `app` folder, found through a `.pth` file, plus a `build-info.json` that tells the game it was installed. With it, `config.py` keeps the data in the user's own folder and reads `.env` from there.

The game always starts as `python -I -m pictureplayoff`: `-I` ignores any other Python on the computer, its `PYTHONPATH` and the user's own packages.

**On Windows**, the Start menu shortcut runs `python\PicturePlayoff.exe -I -m pictureplayoff --window`: a small window (`pictureplayoff/desktop.py`) shows the game's address and QR code, closing it stops the game, and a failed start says why. `PicturePlayoff.exe` is the bundled `pythonw.exe` with the game's name and icon, which Windows shows in the firewall's question and Task Manager. `windows_program.py` changes nothing else in it, and stops the build if a newer Python's program is laid out differently. `python.exe` is there too, for commands in a terminal. The installer compiles the Python files after copying them, for a quick first start.

Installed for everyone, the program goes to `Program Files`, its registry entries to `HKLM` instead of `HKCU`, and the Windows firewall gets a rule that lets devices on private networks in. An installer that needs an administrator starts itself again as one, after its first pages.

**On a Mac**, the app is universal: `build.py` installs Python and the packages twice, for Intel and for Apple silicon, and fuses each pair of binaries with `lipo`. Intel goes first, and Apple silicon then gets exactly the same package versions, because some packages have stopped publishing Intel builds. If Intel ever becomes impossible, `--mac-arch arm64` builds for Apple silicon only. The Python files are compiled ahead of time and the app starts Python with `-B`, so it never writes into its own folder.

The app itself is a small native program, `PicturePlayoff.m`. It shows the window and the menus, and runs the game server as its child (`python3 -I -B -m pictureplayoff --app`), which tells it how things go and stops when the app is gone. `build.py` makes the app's translations from the game's own language files: every text in the program is a `T(@"…")`, and `tests/test_i18n.py` checks that each language has it.

The `.pkg` format (rather than a disk image to drag from) matters here: files installed by macOS's Installer don't carry the "downloaded from the internet" flag, so Gatekeeper checks the package once and never stops the Python inside the app.

## Signing (optional)

Unsigned installers work, but Windows SmartScreen and macOS Gatekeeper warn about them first. To remove the warnings, sign the installers. PicturePlayoff's releases have a signed and notarized Mac installer since 1.0.0. The Windows one isn't signed yet, so the release notes and the README explain the clicks that get past its warning, and its hook is untested:

- **Windows:** set `PICTUREPLAYOFF_WINDOWS_SIGN_COMMAND` to a command that signs the file path it's given in place (for example a small script around `osslsigncode` or `signtool`). The build runs it on `PicturePlayoff.exe`, and NSIS on the installer and the uninstaller. [SignPath](https://signpath.org) signs open-source projects for free; Azure Artifact Signing (formerly Trusted Signing) is a low-cost option.
- **Mac:** with an Apple Developer ID (a paid Apple Developer Program membership), set `PICTUREPLAYOFF_MACOS_APP_IDENTITY` ("Developer ID Application: …") to sign every binary with the hardened runtime, `PICTUREPLAYOFF_MACOS_INSTALLER_IDENTITY` ("Developer ID Installer: …") to sign the package, and `PICTUREPLAYOFF_MACOS_NOTARY_PROFILE` (a `xcrun notarytool store-credentials` profile) to notarize and staple it. The build then checks its work: `codesign --verify --strict` on the app, `pkgutil --check-signature` on the package (its certificate chain must reach Apple's root), and after notarizing, `spctl --assess --type install`, the check Gatekeeper makes when someone opens the download. If Apple refuses the package, the build prints Apple's log, which names each file it refused.

The first time on a Mac:

1. Create a **Developer ID Application** and a **Developer ID Installer** certificate in your Apple Developer account (or in Xcode: Settings → Accounts → Manage Certificates), and install both in the login keychain. `security find-identity -v` should list both as valid; if it doesn't, add Apple's Developer ID intermediate certificate from [apple.com/certificateauthority](https://www.apple.com/certificateauthority/).
2. Save the notary credentials once: `xcrun notarytool store-credentials pictureplayoff --apple-id <Apple ID> --team-id <team ID>`. It asks for an app-specific password, which you make at [account.apple.com](https://account.apple.com).
3. Build with the three variables set, then download the package in a browser, on another Mac or user account, and open it: the installer should start with no warning.

## Keeping it current

- **A newer Python:** pick a release on python-build-standalone's [releases page](https://github.com/astral-sh/python-build-standalone/releases), set `PYTHON_RELEASE` and `PYTHON_VERSION` in `build.py`, and copy the three archives' checksums (`…-install_only_stripped.tar.gz` for `x86_64-pc-windows-msvc`, `aarch64-apple-darwin` and `x86_64-apple-darwin`) from its `SHA256SUMS` file into `PYTHON_SHA256`. Then build and run the smoke test.
- **Packages:** each build installs the newest versions `requirements.txt` allows, so a release picks up fixes automatically. For a repeatable build, pass a pip constraints file: `build.py --constraint pinned.txt`.
- **Never change** `BUNDLE_ID` or `PKG_ID` in `build.py`, or the registry names in `installer.nsi`: they're how an installer recognizes the copy it updates.
