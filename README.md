# Big Trust Alt

[![CI](https://github.com/big-windowmaker/big-trust-alt/actions/workflows/ci.yml/badge.svg)](https://github.com/big-windowmaker/big-trust-alt/actions/workflows/ci.yml)

Find the best way to use a downloaded program on BigLinux, before anything runs.

![DiscordSetup.exe identified as Discord: a warning that it has no digital signature, the package from the BigLinux repositories recommended, and other options below](docs/screenshots/result.png)

- See what a downloaded file is: Windows installers, `.deb`, `.rpm`, AppImage, Arch packages, scripts and more, read by their content and never run.
- Install the Linux version of the program from the repositories, Flathub or the AUR, or open its page on Steam or the official website.
- Get an alternative when there is no Linux version, with a note on how it differs.
- Read the warnings first: a program disguised as a document, no digital signature, a script that downloads and runs code.
- Keep the choice: Wine, Bottles and the file itself stay available, always behind a confirmation.

## Install

Big Trust Alt has no package in the BigLinux repositories. Build it from the recipe in this repository, on BigLinux, Manjaro or Arch:

```sh
git clone https://github.com/big-windowmaker/big-trust-alt.git
cd big-trust-alt/pkgbuild
makepkg -si
```

It needs Python 3.14 or newer, GTK 4 and libadwaita. Pamac installs from the repositories and the AUR, Flatpak from Flathub, and [big-pkg-installer](https://github.com/biglinux/big-pkg-installer) converts `.deb` and `.rpm` files; each one is optional. The [installation guide](docs/10-installation.md) (in Portuguese) lists every dependency and installed file.

## Use

Open a downloaded file with Big Trust Alt from the file manager, or start it from the menu and choose or drop a file. In the Big WindowMaker sessions a double click already opens it; in other desktops, turn on the file association in Preferences.

To look for a program without a file, use **Find an alternative**, for example with "Photoshop":

![Alternatives to Adobe Photoshop: GIMP, already installed, Krita from the repositories and Adobe Creative Cloud on the web, with a note that they are different programs](docs/screenshots/search.png)

| Shortcut | Action |
|---|---|
| `Ctrl+O` | Open a file |
| `Ctrl+F` | Find an alternative |
| `Ctrl+H` | History |
| `Ctrl+,` | Preferences |
| `Ctrl+W` | Close the window |
| `Ctrl+Q` | Quit |

The same analysis works in a terminal:

```sh
big-trust-alt --analyze ~/Downloads/DiscordSetup.exe
big-trust-alt --analyze ~/Downloads/DiscordSetup.exe --json --offline
big-trust-alt --search photoshop
```

```text
DiscordSetup.exe
  Type: Windows installer · x86
  SHA-256: ac228f28664041bed106873a8cccc460fb24d14d2545004bb283f95078665b31
  Identification: Confirmed match — Discord
  [warning] No digital signature.
  Recommended: Discord — BigLinux repositories (extra)
   - Same program: Discord · BigLinux repositories (extra)
   - Same program: Discord · Flathub
   - Same program: Discord · Official website
   - Compatibility layer: Run the Windows file with Wine · Wine
```

`big-trust-alt --help` lists the other options.

## Privacy

Nothing is sent about you or your files. The network is used to ask the AUR about packages, which `--offline` or Preferences turn off, and by Flatpak when it has no local copy of the Flathub list. The history stays on your computer: file name, hash and choice.

## Help

When a program is not recognized, or is taken for another one, use **Report a wrong match** in the result. It copies a report without folder names or personal data, to paste in a [new issue](https://github.com/big-windowmaker/big-trust-alt/issues/new/choose).

## Contributing

The most useful help is a better catalog of programs, in `data/app-db/catalog/`. [CONTRIBUTING.md](CONTRIBUTING.md) says how to add an entry and how to test a change; the [architecture](docs/02-architecture.md) explains the parts. Both are in Portuguese. To run it from the source:

```sh
make build
PYTHONPATH=src python3 -m big_trust_alt
```

## Credits

- [Zorin Exec Guard](https://github.com/ruscher/zorin-exec-guard) and its [App DB](https://github.com/ruscher/zorin-exec-guard-app-db), by Zorin OS Technologies Ltd.: the original idea, and the data that 247 catalog entries started from.
- [big-pkg-installer](https://github.com/biglinux/big-pkg-installer) and [big-executable](https://github.com/biglinux/big-executable): Bruno Gonçalves, Tales A. Mendonça and the BigLinux community.
- [Window Maker](https://www.windowmaker.org), by Alfredo Kojima, and [wlmaker](https://github.com/phkaeser/wlmaker), by Philipp Kaeser, which Big WindowMaker is built on.

Maintained by Rafael Ruscher and Barnabé Di Kartola.

## License

[GPL-3.0-or-later](LICENSE). The catalog data derived from the Zorin Exec Guard App DB (GPL-2.0-or-later) is distributed under GPL-3.0-or-later, as its "or later" clause allows.
