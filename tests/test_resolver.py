import http.client
import io
import json
import urllib.request

import pytest
from builders import build_appimage, build_deb, build_msi, build_pe, build_pkg, build_rpm
from conftest import FakeAur, FakeDesktop, FakeFlatpak, FakeRepos, FakeSystem, FakeTools

from big_trust_alt import providers
from big_trust_alt.core.model import Level, OptionKind, Relation
from big_trust_alt.database.catalog import load
from big_trust_alt.detectors import analyze_file
from big_trust_alt.resolvers import matcher
from big_trust_alt.resolvers.resolver import Preferences, Resolver

FULL = {
    "repos": FakeRepos(
        {
            "chromium": "extra",
            "firefox": "extra",
            "kate": "extra",
            "gimp": "extra",
            "7zip": "extra",
            "spotify-launcher": "extra",
            "discord": "extra",
        }
    ),
    "aur": FakeAur({"google-chrome"}),
    "flatpak": FakeFlatpak(
        {
            "com.google.Chrome",
            "org.mozilla.firefox",
            "com.discordapp.Discord",
            "com.spotify.Client",
            "com.github.dail8859.NotepadNext",
        }
    ),
    "tools": FakeTools(
        wine="/usr/bin/wine", big_pkg_installer="/usr/bin/big-pkg-installer-gui", pamac_installer="/usr/bin/pamac-installer"
    ),
}


def resolve(catalog, path, **system):
    params = dict(FULL)
    params.update(system)
    return Resolver(catalog, FakeSystem(**params), Preferences()).analyze(analyze_file(path))


def kinds(analysis):
    return [(o.kind, o.relation, o.target) for o in analysis.options]


def test_chrome_setup(catalog, write):
    a = resolve(catalog, write("ChromeSetup.exe", build_pe({"ProductName": "Google Installer (x86)", "CompanyName": "Google LLC"})))
    assert a.level == Level.PROBABLE and a.entry_id == "google-chrome"
    assert a.recommended.kind == OptionKind.INSTALL_FLATPAK and a.recommended.relation == Relation.SAME
    assert (OptionKind.INSTALL_AUR, Relation.SAME, "google-chrome") in kinds(a)
    alt = next(o for o in a.options if o.app_id == "chromium")
    assert alt.relation == Relation.ALTERNATIVE and alt.note
    wine = next(o for o in a.options if o.kind == OptionKind.RUN_WINE)
    assert wine.available and wine.experimental  # catalog says the Linux version is the way


def test_discord_confirmed_by_metadata(catalog, write):
    a = resolve(
        catalog,
        write("DiscordSetup.exe", build_pe({"ProductName": "Discord - https://discord.com/", "CompanyName": "Discord Inc."})),
    )
    assert a.level == Level.CONFIRMED and a.entry_id == "discord"
    assert a.recommended.kind == OptionKind.INSTALL_REPO and a.recommended.target == "discord"


def test_firefox_installed_opens_directly(catalog, write):
    a = resolve(
        catalog,
        write("Firefox Setup 133.0.exe", build_pe({"ProductName": "Firefox", "CompanyName": "Mozilla"})),
        desktop=FakeDesktop({"firefox.desktop"}),
    )
    assert a.level == Level.CONFIRMED
    assert a.recommended.kind == OptionKind.OPEN_INSTALLED


def test_notepadpp_alternatives_only(catalog, write):
    a = resolve(catalog, write("npp.8.9.Installer.x64.exe", build_pe({"ProductName": "Notepad++"})))
    assert a.entry_id == "notepad-plus-plus"
    same = [o for o in a.options if o.relation == Relation.SAME]
    assert not same
    alts = {o.app_id for o in a.options if o.relation == Relation.ALTERNATIVE}
    assert alts == {"kate", "notepadnext"}
    assert a.recommended.relation == Relation.ALTERNATIVE and a.recommended.note


def test_spotify(catalog, write):
    a = resolve(catalog, write("SpotifySetup.exe", build_pe({"ProductName": "Spotify", "CompanyName": "Spotify Ltd"})))
    assert a.level == Level.CONFIRMED and a.recommended.target == "spotify-launcher"


def test_unknown_windows_installer(catalog, write):
    a = resolve(catalog, write("random_tool_v2.exe", build_pe({"ProductName": "Random"})))
    assert a.level == Level.UNKNOWN and a.recommended is None
    assert [o.kind for o in a.options] == [OptionKind.RUN_WINE]


def test_deb_prefers_native_before_conversion(catalog, write):
    a = resolve(catalog, write("google-chrome-stable_current_amd64.deb", build_deb("google-chrome-stable")))
    assert a.level == Level.CONFIRMED
    ranks = {o.kind: o.rank for o in a.options}
    assert ranks[OptionKind.INSTALL_FLATPAK] < ranks[OptionKind.CONVERT_PACKAGE]
    assert a.recommended.kind != OptionKind.CONVERT_PACKAGE


def test_rpm_uses_big_pkg_installer(catalog, write):
    a = resolve(catalog, write("unknown-1.0.x86_64.rpm", build_rpm("unknown-thing")))
    conv = next(o for o in a.options if o.kind == OptionKind.CONVERT_PACKAGE)
    assert conv.available and conv.command[0] == "big-pkg-installer-gui"


def test_appimage_runs_only_on_request(catalog, write):
    a = resolve(catalog, write("Thing-x86_64.AppImage", build_appimage()))
    run = [o for o in a.options if o.kind == OptionKind.RUN_NATIVE]
    assert run and a.recommended is None


def test_unknown_script_never_recommended(catalog, write):
    a = resolve(catalog, write("install.sh", "#!/bin/sh\necho hi\n"))
    assert a.recommended is None
    assert [o.kind for o in a.options] == [OptionKind.RUN_NATIVE]


def test_without_wine(catalog, write):
    a = resolve(catalog, write("random.exe", build_pe({})), tools=FakeTools())
    wine = a.options[0]
    assert wine.kind == OptionKind.RUN_WINE and not wine.available and wine.unavailable_reason


def test_without_flatpak(catalog, write):
    a = resolve(catalog, write("SpotifySetup.exe", build_pe({"ProductName": "Spotify"})), flatpak=FakeFlatpak(present=False))
    fp = next(o for o in a.options if o.kind == OptionKind.INSTALL_FLATPAK)
    assert not fp.available and "Flatpak" in fp.unavailable_reason
    assert a.recommended.kind == OptionKind.INSTALL_REPO


def test_offline_aur_still_answers(catalog, write):
    a = resolve(catalog, write("ChromeSetup.exe", build_pe({})), aur=FakeAur(offline=True))
    assert "aur" in a.providers_offline
    assert a.recommended.kind == OptionKind.INSTALL_FLATPAK


def test_ambiguous_match_chooses_nothing(catalog, write):
    a = resolve(catalog, write("TwinSetup.exe", build_pe({})))
    assert a.level == Level.AMBIGUOUS and a.recommended is None
    assert {c.entry_id for c in a.candidates} == {"twin-a", "twin-b"}


def test_choosing_a_candidate(catalog, write):
    path = write("TwinSetup.exe", build_pe({}))
    system = FakeSystem(**FULL)
    system.repos.sync["twin-b"] = "community"
    a = Resolver(catalog, system).analyze(analyze_file(path), chosen="twin-b")
    assert a.entry_id == "twin-b" and a.recommended.target == "twin-b"


def test_msi_vendor_and_product(catalog, write):
    a = resolve(catalog, write("7z2501-x64.msi", build_msi("7-Zip (x64 edition) Package", "Igor Pavlov")))
    assert a.level == Level.CONFIRMED and a.entry_id == "7zip"
    wine = next(o for o in a.options if o.kind == OptionKind.RUN_WINE)
    assert wine.command[:3] == ["wine", "msiexec", "/i"]


def test_photoshop_alternative_is_labelled(catalog, write):
    a = resolve(catalog, write("Photoshop_Set-Up.exe", build_pe({"ProductName": "Adobe Photoshop"})))
    assert a.recommended.app_id == "gimp" and a.recommended.relation == Relation.ALTERNATIVE


def test_malicious_name_stays_one_argument(catalog, write):
    name = "x; rm -rf ~ $(touch pwned) `id`.exe"
    a = resolve(catalog, write(name, build_pe({})))
    wine = next(o for o in a.options if o.kind == OptionKind.RUN_WINE)
    assert wine.command[0] == "wine" and wine.command[1].endswith(name) and len(wine.command) == 2


def test_prefer_flatpak_and_hide_aur(catalog, write):
    path = write("DiscordSetup.exe", build_pe({"ProductName": "Discord"}))
    r = Resolver(catalog, FakeSystem(**FULL), Preferences(prefer_flatpak=True, show_aur=False))
    a = r.analyze(analyze_file(path))
    assert a.recommended.kind == OptionKind.INSTALL_FLATPAK
    a = r.analyze(analyze_file(write("ChromeSetup.exe", build_pe({}))))
    assert not [o for o in a.options if o.kind == OptionKind.INSTALL_AUR]


def test_search(catalog):
    r = Resolver(catalog, FakeSystem(**FULL))
    assert r.search("photoshop")[0]["id"] == "photoshop"
    opts, unanswered = r.entry_analysis("photoshop")
    assert not unanswered
    assert opts and opts[0].app_id == "gimp"


def test_installed_cli_tool_is_recommended(catalog, write):
    repos = FakeRepos({"7zip": "extra", "kate": "extra"}, installed={"7zip"})
    a = resolve(catalog, write("7z2501-x64.msi", build_msi("7-Zip (x64 edition) Package", "Igor Pavlov")), repos=repos)
    assert a.recommended.kind == OptionKind.OPEN_INSTALLED and a.recommended.relation == Relation.SAME
    assert not a.recommended.available and a.recommended.unavailable_reason


def test_unknown_deb_recommends_big_pkg_installer(catalog, write):
    a = resolve(catalog, write("some-tool_1.0_amd64.deb", build_deb("some-tool")))
    assert a.level == Level.UNKNOWN
    assert a.recommended.kind == OptionKind.CONVERT_PACKAGE


def test_deb_without_native_is_converted(catalog, write):
    a = resolve(
        catalog,
        write("google-chrome-stable_current_amd64.deb", build_deb("google-chrome-stable")),
        flatpak=FakeFlatpak(),
        aur=FakeAur(),
    )
    assert a.entry_id == "google-chrome"
    assert a.recommended.kind == OptionKind.CONVERT_PACKAGE


@pytest.mark.parametrize(
    "name,data",
    [
        ("lib.dll", build_pe({"ProductName": "x"})),
        ("a.ps1", "Write-Host hi\r\n"),
    ],
)
def test_library_and_powershell_have_no_run(catalog, write, name, data):
    path = write(name, data)
    report = analyze_file(path)
    if name == "lib.dll":
        report.metadata["pe.type"] = "dll"
    assert not Resolver(catalog, FakeSystem(**FULL)).analyze(report).options


@pytest.mark.parametrize("first,command", [("#!/bin/sh\n", []), ("", ["sh"])])
def test_script_without_shebang_uses_sh(catalog, write, first, command):
    path = write("install.sh", first + "echo hi\n")
    assert resolve(catalog, path).options[0].command == [*command, path]


def test_package_file_needs_pamac_name(catalog, write):
    good, bad = (resolve(catalog, write(n, build_pkg("thing"))).options[0] for n in ("a.pkg.tar.xz", "a.tar.xz"))
    assert good.available and good.command[:2] == ["pamac-installer", "--"]
    assert not bad.available and ".pkg.tar" in bad.unavailable_reason


def test_vendor_alone_identifies_nothing(catalog, write):
    a = resolve(catalog, write("tool.exe", build_pe({"ProductName": "Tool", "CompanyName": "Spotify Ltd"})))
    assert a.level == Level.UNKNOWN and not a.candidates
    a = resolve(catalog, write("ChromeSetup.exe", build_pe({"CompanyName": "Spotify Ltd"})))
    assert [c.entry_id for c in a.candidates] == ["google-chrome"]


def test_user_remote_installs_for_user(catalog, write):
    flatpak = FakeFlatpak()
    flatpak.remote_of = lambda _app_id: ("flathub", "--user")
    a = resolve(catalog, write("ChromeSetup.exe", build_pe({})), flatpak=flatpak)
    assert "--user" in a.recommended.command and "--system" not in a.recommended.command


class _Answer(io.BytesIO):
    def __enter__(self):
        return self


@pytest.mark.parametrize(
    "answer",
    [
        b"<html>",
        b"[]",
        b'{"type": "error", "error": "x"}',
        b'{"type": "multiinfo", "results": [{"Name": "a", "NumVotes": "x"}]}',
        b'{"type": "multiinfo", "results": [1]}',
        http.client.BadStatusLine("x"),
        OSError("offline"),
    ],
)
def test_odd_aur_answer_is_unavailable(monkeypatch, answer):
    def urlopen(_request, timeout):
        if isinstance(answer, Exception):
            raise answer
        return _Answer(answer)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(providers.ProviderUnavailable):
        providers.Aur().info(["a"])


def test_aur_answer(monkeypatch):
    answer = json.dumps({"type": "multiinfo", "results": [{"Name": "a", "Version": "1-1", "OutOfDate": 5}]}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda _request, timeout: _Answer(answer))
    found = providers.Aur().info(["a", "b"])
    assert found["a"].out_of_date and not found["a"].maintainer and found["b"] is None


def test_failed_command_is_unavailable():
    with pytest.raises(providers.ProviderUnavailable):
        providers.run(["false"])
    assert providers.run(["printf", r"/usr/caf\351\n"]) == "/usr/caf\ufffd\n"


def test_installed_aur_package_opens(catalog, write):
    a = resolve(
        catalog,
        write("ChromeSetup.exe", build_pe({})),
        repos=FakeRepos(installed={"google-chrome"}),
        desktop=FakeDesktop({"google-chrome.desktop"}),
    )
    assert a.recommended.kind == OptionKind.OPEN_INSTALLED and a.recommended.available
    assert not [o for o in a.options if o.relation == Relation.SAME and o is not a.recommended]


def test_sibling_packages_have_own_titles(catalog):
    entry = {"id": "x", "name": "X", "linux": {"packages": ["x-gtk", "x-qt"]}}

    def options(installed=()):
        system = FakeSystem(repos=FakeRepos({"x-gtk": "extra", "x-qt": "extra"}, installed))
        return Resolver(catalog, system).app_options(entry, Relation.SAME, set())

    assert [o.title for o in options()] == ["X (x-gtk)", "X (x-qt)"]
    assert [(o.kind, o.title) for o in options({"x-qt"})] == [(OptionKind.OPEN_INSTALLED, "X")]


@pytest.mark.parametrize("product", ["Dolphin", "Ark", "Spectacle"])
def test_linux_only_program_refuses_windows_file(write, product):
    catalog = load()
    assert any(e["name"] == product for e in catalog.entries.values())
    a = resolve(catalog, write("setup.exe", build_pe({"ProductName": product, "CompanyName": "Someone Else"})))
    assert not a.entry_id and a.level == Level.UNKNOWN


def test_flathub_wins_over_other_remotes(monkeypatch):
    answers = {
        "remotes": "evil\nflathub\nlast\n",
        "list": "",
        "remote-ls": "org.x.X\tevil\norg.x.X\tflathub\norg.x.X\tlast\norg.y.Y\tevil\n",
    }
    monkeypatch.setattr(providers.Flatpak, "available", lambda _self: True)
    monkeypatch.setattr(providers, "run", lambda cmd, timeout=15: answers[cmd[1]])
    flatpak = providers.Flatpak()
    assert flatpak.remote_of("org.x.X")[0] == "flathub" and flatpak.remote_of("org.y.Y")[0] == "evil"


def test_flatpak_without_remotes_has_answered(monkeypatch):
    monkeypatch.setattr(providers.Flatpak, "available", lambda _self: True)
    monkeypatch.setattr(providers, "run", lambda cmd, timeout=15: "")
    assert providers.Flatpak().remote_of("org.x.X") == ("", "")


def test_choice_without_candidate_stands(catalog, write):
    report = analyze_file(write("setup.exe", build_pe({})))
    a = Resolver(catalog, FakeSystem(**FULL), Preferences()).analyze(report, chosen="gimp")
    assert a.entry_id == "gimp"


@pytest.mark.parametrize("maintainer,out_of_date", [("someone", True), ("", False)])
def test_neglected_aur_package_is_never_recommended(catalog, write, maintainer, out_of_date):
    aur = FakeAur()
    aur.info = lambda names: {n: providers.AurPackage(n, "1", 1, 0.1, maintainer, out_of_date, "") for n in names}
    a = resolve(catalog, write("ChromeSetup.exe", build_pe({})), aur=aur, flatpak=FakeFlatpak(), repos=FakeRepos())
    assert any(o.kind == OptionKind.INSTALL_AUR and o.experimental for o in a.options)
    assert a.recommended.kind != OptionKind.INSTALL_AUR


def test_entry_formats_limit_the_match(catalog, write):
    catalog.entries["google-chrome"]["match"]["formats"] = ["exe"]
    assert resolve(catalog, write("ChromeSetup.exe", build_pe({}))).entry_id == "google-chrome"
    assert not resolve(catalog, write("ChromeSetup.msi", build_msi("Other", "Other"))).entry_id


@pytest.mark.parametrize("url,recommended", [("https://dl.flathub.org/repo/", True), ("https://evil.example/repo", False)])
def test_third_party_flatpakref_needs_consent(catalog, write, url, recommended):
    path = write("a.flatpakref", f"[Flatpak Ref]\nName=org.x.X\nTitle=X\nUrl={url}\n")
    a = resolve(catalog, path)
    (option,) = [o for o in a.options if o.kind == OptionKind.INSTALL_FLATPAKREF]
    assert (a.recommended is option) == recommended
    assert ("evil.example" in option.confirm) != recommended


def test_flatpak_bundle_needs_consent(catalog, write):
    a = resolve(catalog, write("a.flatpak", b"flatpak\x00\x00\x00\x90\x01"))
    (option,) = [o for o in a.options if o.kind == OptionKind.INSTALL_FLATPAKREF]
    assert "repository" in option.confirm and a.recommended is None


@pytest.mark.parametrize(
    "origin,site,same",
    [
        ("dl.example.com.br", "www.example.com.br", True),
        ("evil.com.br", "example.com.br", False),
        ("evil.github.io", "example.github.io", False),
        ("evilexample.com", "example.com", False),
        ("dl.example.com", "example.com", True),
        ("a.co", "b.co", False),
        ("get.example.io", "example.io", True),
    ],
)
def test_neighbor_hosts_are_no_site(origin, site, same):
    assert matcher._on_site(origin, site) == same
