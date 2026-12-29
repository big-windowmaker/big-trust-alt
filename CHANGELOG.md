# Changelog

## 0.2.1 - 2026-12-29

- A janela encolhe até 360 px de altura, para caber acima do teclado virtual acoplado em uma tela de 768 linhas.

## 0.2.0 - 2026-12-28

Melhorias de 2026 por Rafael Ruscher (rruscher@gmail.com).

Segurança:

- O nome do arquivo não vira comando no terminal, e módulos Python plantados na pasta do download não são carregados.
- Um pacote, `.flatpakref` ou conversão só segue se o arquivo ainda é o que foi analisado.
- Um `.flatpakref` de fora do Flathub nunca é a opção recomendada e pede confirmação com o nome do repositório. Um `.flatpak` avulso, que pode trazer o próprio repositório, também pede.
- Um pacote do Arch que se descreve duas vezes só é instalado se o Pacman lê o mesmo que foi mostrado.
- Arquivos feitos para gastar memória ou tempo (`.tar`, MSIX, RPM, scripts) são lidos dentro de um limite.
- Avisos novos ou corrigidos: extensão escondida por espaços ou caracteres sem desenho, assinatura do Windows forjada, script lido só em parte, comandos perigosos que passavam sem aviso. Um documento do Word ou do Excel não é mais chamado de programa disfarçado, nem um nome em persa ou com emoji de nome enganoso, nem um `.gz` que não é `.tar` de danificado.

Interface:

- Os avisos sobre o arquivo aparecem na página do resultado, antes das opções.
- A página cabe em 360 px, a de instalação é percorrida pelo teclado, e fechar a janela durante uma instalação pede confirmação.
- Depois de instalar, o resultado volta atualizado.
- A resposta de cada ação fica na tela até ser fechada, em vez de sumir em segundos.
- 29 idiomas, incluindo as notas do catálogo e a entrada no menu.
- Ao soltar mais de 4 arquivos, o programa diz quantos abriu. Scripts do PowerShell (`.ps1`) entram na associação de arquivos.
- O terminal espera um Enter antes de fechar, para dar tempo de ler as mensagens do programa.
- Um link que não abre é avisado e entra no histórico como falha.
- O programa não fecha mais sozinho, em um sistema sem o serviço de acessibilidade, ao copiar, instalar ou limpar o histórico.
- Uma instalação só é dada como verificada quando o pacote certo está instalado, e cancelar tarde demais não esconde que ela terminou.

Dados:

- Um `mimeapps.list` que o programa não consegue ler fica como está: antes, as associações eram apagadas.
- Desligar a associação feita nesta versão devolve os programas de antes mesmo sem o arquivo de preferências.
- Preferências que não podem ser gravadas voltam ao valor anterior e dizem por quê.

Catálogo e opções:

- 361 entradas. Nomes de instaladores parecidos não são mais confundidos, e pacotes que deixaram de existir foram trocados.
- Um programa instalado pelo AUR é reconhecido como instalado.

Pacote e documentação:

- Exige Python 3.14, que lê os pacotes `.zst`, e libadwaita 1.7. O PKGBUILD lista todas as dependências, obrigatórias e opcionais.
- README novo, com capturas nos temas claro e escuro, dados gerais, instalação, uso e solução de problemas.
- A janela Sobre mostra os créditos das melhorias de 2026.

## 0.1.1 - 2026-11-12

- O Big Trust Alt se declara para todos os tipos que analisa (`.deb`, `.rpm`, AppImage, executáveis ELF, scripts, `.jar`, `.flatpakref`), além dos do Windows. Nas sessões Big WindowMaker ele abre primeiro (padrão do big-wm); nos outros desktops, pela opção das Preferências, que agora cobre todos esses tipos.
- `.deb`/`.rpm` sem equivalente nativo: o big-pkg-installer passa a ser a recomendação (antes, nenhuma).
- `--dissociate` também limpa as entradas "Abrir com" gravadas pela 0.1.0.

## 0.1.0 - 2026-11-12

Primeira versão.

- Identificação pelo conteúdo (sem executar): PE/.exe (version info, .NET, assinatura, instalador), MSI, MSIX/AppX, ELF/AppImage, .deb, .rpm, pacotes do Arch, .jar, scripts, .bat/.cmd/.ps1, .flatpakref, tar/zip.
- Avisos: extensão falsa ou dupla, nome com caracteres invisíveis, arquitetura diferente, indícios em scripts, arquivo alterado depois da análise.
- Catálogo próprio, esquema v1 validado: 358 entradas verificadas, a partir da Zorin Exec Guard App DB e da lista do projeto.
- Opções: aplicativo instalado, repositórios (Pamac), Flathub, AUR (com aviso), site oficial, Steam, big-pkg-installer para .deb/.rpm, Wine/Bottles/Java só por escolha e com confirmação.
- Interface GTK4/libadwaita: recomendação explicada, alternativas rotuladas, detalhes técnicos, busca sem arquivo, histórico, preferências, associação de arquivos reversível.
- CLI: `--analyze`, `--search`, `--json`, `--offline`, `--associate/--dissociate`, `--diagnostics`.
- Traduções pt_BR e en.
