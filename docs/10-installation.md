# 10: Instalação e empacotamento

O pacote pronto está nos [Releases](https://github.com/big-windowmaker/big-trust-alt/releases/latest); o [README](../README.md#-install) mostra os comandos. Para gerar do código:

```sh
cd pkgbuild && makepkg -si           # da tag da versão (pkgver)
BIG_TRUST_ALT_SOURCE="git+file://$PWD/..#branch=main" makepkg -si   # do clone local
```

| Pacote | Para quê |
|---|---|
| `python` 3.14, `python-gobject`, `gtk4`, `libadwaita` 1.7, `glib2`, `pango` | a janela (GTK4 + libadwaita) |
| `bash` | o lançador e o script que abre um programa no terminal |
| `pacman` | o que está instalado e nos repositórios (`pacman -Qq` / `-Sl`) |
| `hicolor-icon-theme` | ícones |
| `pamac-gtk` (opcional) | instalar dos repositórios e do AUR com revisão da transação (`pamac-installer`) |
| `flatpak` (opcional) | aplicativos do Flathub; o Bottles também vem por ele |
| `big-pkg-installer` (opcional) | converter e instalar `.deb` e `.rpm` |
| `wine` (opcional) | executar programas do Windows, por escolha sua |
| `java-runtime`, por exemplo o `jre-openjdk` (opcional) | executar aplicativos Java (`.jar`) |
| `steam` (opcional) | abrir na loja do Steam os jogos que têm versão para Linux |
| `xdg-terminal-exec` (opcional) | abrir programas no terminal da sua escolha |

Para compilar: `git` e `gettext`; para os testes, `python-pytest`.
Remover: `sudo pacman -R big-trust-alt` (as preferências ficam em
`~/.config/big-trust-alt/` e o histórico em `~/.local/state/big-trust-alt/`).

O pacote roda `make build` (traduções), `make check` (catálogo + testes) e `make install DESTDIR=…`:

| Caminho | Conteúdo |
|---|---|
| `/usr/bin/big-trust-alt` | lançador (`python3 -P -m big_trust_alt` com `PYTHONPATH=/usr/share/big-trust-alt`) |
| `/usr/share/big-trust-alt/` | código, `app-db/catalog/*.json`, `schemas/` |
| `/usr/share/applications/io.github.big_windowmaker.BigTrustAlt.desktop` | tipos que o programa analisa declarados, sem padrão gravado |
| `/usr/share/metainfo/…metainfo.xml` | AppStream (validado com `appstreamcli`) |
| `/usr/share/icons/hicolor/{scalable,symbolic}/apps/` | ícones |
| `/usr/share/locale/*/LC_MESSAGES/big-trust-alt.mo` | traduções (29 idiomas) |

**Validado em 12/11/2026:**

- `makepkg` sem erros; o `check()` passa (catálogo e testes).
- `namcap` só aponta dependências implícitas (bash), além do `pacman` que é chamado em tempo de execução.
- Instalado com `pacman -U`.
- `big-trust-alt --version` e `--analyze` funcionam a partir de `/usr`.
- `gio mime application/x-msdownload` aponta para o app.
- `pacman -R` não deixa arquivos, limpa o cache MIME e o `.exe` volta a não ter padrão. Reinstalado em seguida.

**Arquivos do usuário** (criados só quando usados, nunca pelo pacote):

- `~/.config/big-trust-alt/settings.json`
- `~/.local/state/big-trust-alt/history.jsonl`
- `~/.local/share/big-trust-alt/catalog/` (sobreposição)
- `~/.config/mimeapps.list`, só pela opção de associação, que é reversível.

Sem caminhos fixos de usuário. O código roda igual instalado ou do clone (`PYTHONPATH=src`).
