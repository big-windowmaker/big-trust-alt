#!/usr/bin/env python3
"""Refresh po/big-trust-alt.pot from every text a person reads, and merge it into the catalogs.

The texts come from the program, the menu entry, the software-center page and the notes of the
application catalog, which hold only the English text. `make build` puts the translations in place.
"""

import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POT = ROOT / "po/big-trust-alt.pot"
DATA = "data/desktop/io.github.big_windowmaker.BigTrustAlt"
NAMES = ("Big Trust Alt", "Big WindowMaker")  # the same in every language


def quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def notes() -> Iterator[tuple[str, str]]:
    """Each English note of the application catalog, with the file it is in."""
    for path in sorted((ROOT / "data/app-db/catalog").glob("*.json")):
        for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]:
            blocks = [entry.get("message"), entry.get("windows", {}).get("note")]
            blocks += [alternative.get("note") for alternative in entry.get("alternatives", ())]
            for block in blocks:
                if block:
                    yield str(path.relative_to(ROOT)), block["en"]


def run(*command: str, text: str | None = None) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, input=text, stdout=subprocess.PIPE, encoding="utf-8").stdout


def extract() -> str:
    version = re.findall(r'__version__ = "(.+)"', (ROOT / "src/big_trust_alt/__init__.py").read_text(encoding="utf-8"))[0]
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    names = build / "names.po"
    names.write_text("\n".join(f'msgid {quoted(name)}\nmsgstr ""\n' for name in NAMES), encoding="utf-8")
    common = ["--from-code=UTF-8", "--add-location=file", "--output=-", f"--exclude-file={names}"]
    program = run(
        "xgettext",
        "--language=Python",
        "--keyword=_",
        "--package-name=big-trust-alt",
        f"--package-version={version}",
        "--msgid-bugs-address=https://github.com/big-windowmaker/big-trust-alt/issues",
        *common,
        *sorted(str(path.relative_to(ROOT)) for path in (ROOT / "src").rglob("*.py")),
    )
    menu_keys = ["--keyword", "--keyword=GenericName", "--keyword=Comment", "--keyword=Keywords"]
    menu = run("xgettext", "--language=Desktop", *menu_keys, *common, f"{DATA}.desktop.in")
    # Gettext's own rules leave the release notes out; those of AppStream, where installed, do not.
    rules = max(Path("/usr/share").glob("gettext-*/its/metainfo.its"))
    page = run("xgettext", f"--its={rules}", *common, f"{DATA}.metainfo.xml.in")
    header = 'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
    catalog = header + "\n".join(f'#: {path}\nmsgid {quoted(text)}\nmsgstr ""\n' for path, text in notes())
    parts = []
    for name, text in (("program", program), ("menu", menu), ("page", page), ("notes", run("msguniq", "-", text=catalog))):
        parts.append(build / f"{name}.pot")
        parts[-1].write_text(text.replace("charset=CHARSET", "charset=UTF-8"), encoding="utf-8")
    return run("msgcat", "--use-first", "--add-location=file", *map(str, parts))


def main() -> int:
    def undated(text: str) -> str:
        return re.sub(r'"POT-Creation-Date: .*\n', "", text)

    pot = extract()
    if not POT.exists() or undated(POT.read_text(encoding="utf-8")) != undated(pot):
        POT.write_text(pot, encoding="utf-8")
    incomplete = False
    for lang in (ROOT / "po/LINGUAS").read_text(encoding="utf-8").split():
        catalog = f"po/{lang}.po"
        run("msgmerge", "--quiet", "--update", "--backup=none", "--add-location=file", catalog, str(POT))
        state = subprocess.run(
            ["msgfmt", "--check", "--statistics", "-o", "/dev/null", catalog],
            cwd=ROOT,
            check=True,
            capture_output=True,
            encoding="utf-8",
            env={"PATH": "/usr/bin", "LC_ALL": "C"},
        ).stderr.strip()
        incomplete |= "," in state
        print(f"{lang}: {state}")
    return int(incomplete)


if __name__ == "__main__":
    sys.exit(main())
