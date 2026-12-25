# Security

PicturePlayoff is built for a trusted home or office network. It has no player accounts, and it isn't meant to be reachable from the internet. Its protections (who counts as an admin, the cross-site request guard, how API keys are kept) are described in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#security-model).

## Supported versions

Only the latest release gets fixes. Updating means running the newer installer (or pulling the newer source code); your data stays.

## Reporting a vulnerability

Please don't open a public issue. Report it privately with **Report a vulnerability** on the repository's **Security** tab, with:

- what you found and what someone could do with it;
- how to reproduce it;
- your PicturePlayoff version (**Settings → About**) and how you run it (installer, source code or Docker).

Problems worth reporting include: a device on the network reading an API key, changing settings or deleting from the Gallery without admin rights, finding out who made a picture before the results, or running code on the computer that runs the game.

Running PicturePlayoff open to the internet, or someone with access to its data folder reading the keys stored there, is outside what it protects against.
