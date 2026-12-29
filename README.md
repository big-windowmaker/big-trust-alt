# Big Trust Alt

<div align="center">

<img src="data/icons/hicolor/scalable/apps/io.github.big_windowmaker.BigTrustAlt.svg" width="112" alt="Big Trust Alt icon: a blue shield with a path that splits in two and a green check mark">

**Find the best way to use a downloaded program on BigLinux, before anything runs.**

[![CI](https://github.com/big-windowmaker/big-trust-alt/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/big-windowmaker/big-trust-alt/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/big-windowmaker/big-trust-alt?label=release&color=2d85c6)](https://github.com/big-windowmaker/big-trust-alt/releases/latest)
[![29 languages](https://img.shields.io/badge/languages-29-2ea44f)](po/LINGUAS)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/result-dark.png">
  <img src="docs/screenshots/result.png" width="620" alt="DiscordSetup.exe identified as Discord: the package from the BigLinux repositories recommended, and Flathub, the official website and Wine below">
</picture>

</div>

You downloaded a `.exe`, a `.deb` or a script. Big Trust Alt reads the file, says which program it is and what deserves a second look, and offers the version made for your system.

- 🔎 **Know what the file is.** It is identified by its content and never run.
- 🐧 **Install the Linux version** from the repositories, Flathub or the AUR, or open its page on Steam or the official website.
- 🔁 **Get an alternative** when there is no Linux version, with a note on how it differs.
- ⚠️ **Read the warnings first:** a program disguised as a document, no digital signature, a script that downloads and runs code.
- 🤝 **Keep the choice.** Wine, Bottles and the file itself stay available, always behind a confirmation.

[📊 At a glance](#-at-a-glance) · [📸 Screenshots](#-screenshots) · [📥 Install](#-install) · [📦 Dependencies](#-dependencies) · [🚀 Use](#-use) · [🔒 Privacy and safety](#-privacy-and-safety) · [🆘 Help](#-help) · [🔨 Contributing](#-contributing) · [🙏 Credits](#-credits)

## 📊 At a glance

| | |
|---|---|
| 🏷️ **Package and command** | `big-trust-alt` |
| 💻 **Systems** | BigLinux, Big WindowMaker, Manjaro and Arch Linux |
| 🖥️ **Sessions** | X11 and Wayland, tested on Window Maker and wlmaker |
| 🧰 **Made with** | Python 3.14, GTK 4 and libadwaita |
| 📚 **Catalog** | 361 programs, each with the date it was checked |
| 🌍 **Languages** | 29, menu entry and catalog notes included |
| ⚡ **Speed** | up to 22 ms to identify a file, plus the time to read it for its SHA-256 ([measurements](docs/09-tests.md#desempenho-medido)) |
| 📄 **License** | GPL-3.0-or-later |

### 🗂️ What it recognizes

| Made for | Files |
|---|---|
| 🪟 Windows | `.exe`, `.msi`, `.msix`, `.appx`, `.bat`, `.cmd`, `.ps1` |
| 🐧 Linux | `.deb`, `.rpm`, AppImage, `.flatpakref`, `.flatpak`, `.pkg.tar.zst`, `.sh`, `.run`, ELF programs |
| 📦 Either | `.jar`, `.zip`, `.tar.gz`, `.tar.xz`, `.tar.zst`, `.tar.bz2` |

### 🧭 Where it looks, in order

1. ✅ A program already installed on your computer.
2. 🏛️ The system repositories, through Pamac.
3. 📦 Flathub. **Prefer Flatpak**, in Preferences, puts it before the repositories.
4. 🎮 Steam, for games with a Linux version.
5. 🧪 The AUR, with a warning that its packages come from the community.
6. 🌐 The official website.
7. 🔁 Another program that does the same job, always labeled as a different one.
8. 🍷 Wine or Bottles, offered and never recommended.

## 📸 Screenshots

| 🏠 Start: drop a file or choose one | ⚠️ A program disguised as a document |
|---|---|
| <img src="docs/screenshots/home.png" alt="First window, with the buttons Choose a file and Find a Linux alternative for a program"> | <img src="docs/screenshots/warning.png" alt="Invoice_December.pdf.exe with a red card about its double extension and a yellow one about the missing digital signature"> |

| 🔁 Alternatives to a Windows program | 📜 A script, read before it runs |
|---|---|
| <img src="docs/screenshots/search.png" alt="Alternatives to Adobe Photoshop: GIMP, already installed, Krita from the repositories and Adobe Creative Cloud on the web"> | <img src="docs/screenshots/script-content.png" alt="Content of install.sh, with hints that it downloads and runs code, asks for administrator rights and starts by itself"> |

| 🛑 Running the original file asks first | ⚙️ Preferences |
|---|---|
| <img src="docs/screenshots/confirm.png" alt="Question before running DiscordSetup.exe with Wine, with what the program will be able to do, the notes about the file and its SHA-256"> | <img src="docs/screenshots/preferences.png" alt="Preferences: prefer Flatpak, show AUR packages, keep a history and open downloaded programs with Big Trust Alt"> |

## 📥 Install

Big Trust Alt is not in the BigLinux repositories. Install the package of the [latest release](https://github.com/big-windowmaker/big-trust-alt/releases/latest), on BigLinux, Manjaro or Arch:

```sh
address=https://github.com/big-windowmaker/big-trust-alt/releases/download/v0.2.1
curl -fLO $address/big-trust-alt-0.2.1-1-any.pkg.tar.zst &&
curl -fLO $address/SHA256SUMS &&
sha256sum -c SHA256SUMS &&
sudo pacman -Syu &&
sudo pacman -U big-trust-alt-0.2.1-1-any.pkg.tar.zst
```

### 🔧 Or build the package

```sh
git clone https://github.com/big-windowmaker/big-trust-alt.git
cd big-trust-alt/pkgbuild
makepkg -si
```

`makepkg` installs what is missing, runs the tests and builds the released version.

### 🗑️ Remove

```sh
sudo pacman -Rn big-trust-alt
```

If you made Big Trust Alt the default for downloaded files, turn that off in Preferences first: your previous choices come back. The [installation guide](docs/10-installation.md) (in Portuguese) lists every installed file and what stays in your home folder.

## 📦 Dependencies

`pacman` installs the required ones. The list that counts is the one in the [PKGBUILD](pkgbuild/PKGBUILD).

| Required | What for |
|---|---|
| `python` 3.14 or newer, `python-gobject` | the program |
| `gtk4`, `libadwaita` 1.7 or newer, `glib2`, `pango`, `hicolor-icon-theme` | the window and its icons |
| `pacman` | what is installed and in the repositories |
| `bash` | the launcher, and opening a program in a terminal |

| Optional | What it adds |
|---|---|
| `pamac-gtk` | install from the repositories and the AUR, reviewing the changes first |
| `flatpak` | applications from Flathub, Bottles among them |
| [`big-pkg-installer`](https://github.com/biglinux/big-pkg-installer) | convert and install `.deb` and `.rpm` packages |
| `wine` | run Windows programs, when you choose to |
| `java-runtime`, such as `jre-openjdk` | run Java applications (`.jar`) |
| `steam` | open the store page of games |
| `xdg-terminal-exec` | open programs in the terminal of your choice |

To build: `base-devel`, `git` and `gettext`; for the tests, `python-pytest`.

## 🚀 Use

1. 📂 Open a downloaded file with **Big Trust Alt** from the file manager, or start it from the menu and drop the file on the window.
2. 👀 Read what the file is and the warnings, if any.
3. ✅ Choose the recommended option, or another one below it. Pamac shows the changes before it installs anything.

To look for a program without a file, use **Find a Linux alternative for a program**.

> [!TIP]
> In the Big WindowMaker sessions a double click on a downloaded program already opens Big Trust Alt. In other desktops, turn on **Open downloaded programs and packages with Big Trust Alt** in Preferences.

### ⌨️ Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+O` | Open a file |
| `Ctrl+F` | Find an alternative |
| `Ctrl+H` | History |
| `Ctrl+,` | Preferences |
| `Ctrl+W` | Close the window |
| `Ctrl+Q` | Quit |

### 💻 In a terminal

```sh
big-trust-alt --analyze ~/Downloads/DiscordSetup.exe
big-trust-alt --analyze ~/Downloads/DiscordSetup.exe --json --offline
big-trust-alt --search photoshop
```

```text
DiscordSetup.exe
  Type: Windows installer (Squirrel) · x86
  SHA-256: 03e2179416784ed9b181bec6dbc15ef8e451f2dfa69b2c81ebbb97dae7b892de
  Identification: Confirmed match · Discord
  [info] Has a digital signature; it was not verified here.
  Recommended: Discord · BigLinux repositories (extra)
   - Same program: Discord · BigLinux repositories (extra)
   - Same program: Discord · Flathub
   - Same program: Discord · Official website
   - Compatibility layer: Run the Windows file with Wine · Wine
```

`big-trust-alt --help` lists the other options.

## 🔒 Privacy and safety

- 🙈 **Nothing is sent about you or your files.** The network is used to ask the AUR about packages, which `--offline` or Preferences turn off, and by Flatpak when it has no local copy of the Flathub list.
- 🗃️ **The history stays on your computer:** file name, hash and choice. Preferences can turn it off.
- 🔐 **It never runs as administrator.** Pamac and Flatpak ask the system for the permission they need.
- 🧾 **The file is checked again** before it is run, installed or converted. If it changed since the analysis, the program refuses it.

> [!IMPORTANT]
> Big Trust Alt is not an antivirus. Recognizing a program does not mean that the file is safe, and Wine does not keep a program away from your files.

## 🆘 Help

| What happens | What to do |
|---|---|
| The program is not recognized, or is taken for another one | use **Report a wrong match** in the result: it copies a report without folder names or personal data, to paste in a [new issue](https://github.com/big-windowmaker/big-trust-alt/issues/new/choose) |
| The Flathub options are missing or disabled | install `flatpak` and add the [Flathub repository](https://flathub.org/setup) |
| Installing from the repositories fails with "Pamac is not installed" | install `pamac-gtk` |
| A `.deb` or `.rpm` cannot be converted | install `big-pkg-installer` |
| A double click opens another program | turn on the file association in Preferences |

For any other problem, open an [issue](https://github.com/big-windowmaker/big-trust-alt/issues/new/choose) with the output of `big-trust-alt --diagnostics`, which has no personal data.

## 🔨 Contributing

The most useful help is a better catalog of programs, in `data/app-db/catalog/`. [CONTRIBUTING.md](CONTRIBUTING.md) says how to add an entry and how to test a change; the [architecture](docs/02-architecture.md) explains the parts. Both are in Portuguese. To run it from the source:

```sh
make build
PYTHONPATH=src python3 -m big_trust_alt
```

## 🙏 Credits

- ✨ **2026 improvements:** Rafael Ruscher ([rruscher@gmail.com](mailto:rruscher@gmail.com)).
- 👥 **Maintainers:** Rafael Ruscher and Barnabé Di Kartola.
- 💡 [Zorin Exec Guard](https://github.com/ruscher/zorin-exec-guard) and its [App DB](https://github.com/ruscher/zorin-exec-guard-app-db), by Zorin OS Technologies Ltd.: the original idea, and the data that 247 catalog entries started from.
- 📦 [big-pkg-installer](https://github.com/biglinux/big-pkg-installer) and [big-executable](https://github.com/biglinux/big-executable): Bruno Gonçalves, Tales A. Mendonça and the BigLinux community.
- 🪟 [Window Maker](https://www.windowmaker.org), by Alfredo Kojima, and [wlmaker](https://github.com/phkaeser/wlmaker), by Philipp Kaeser, which Big WindowMaker is built on.

<p align="center">
  <img src="docs/screenshots/credits.png" width="420" alt="Credits page of the About window: code by Rafael Ruscher and Barnabé Di Kartola, 2026 improvements by Rafael Ruscher">
</p>

## 📄 License

[GPL-3.0-or-later](LICENSE). The catalog data derived from the Zorin Exec Guard App DB (GPL-2.0-or-later) is distributed under GPL-3.0-or-later, as its "or later" clause allows.
