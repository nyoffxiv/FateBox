# FGA Multibox 1.2

Abre várias instâncias do LDPlayer (Fate/Grand Order + FGA) com configuração leve e **vigia** cada uma:
se travar, fecha e reabre o Fate (e, se preciso, o emulador), aperta o play do FGA e avisa no Telegram/Discord.

## Usar
- **Com o .exe:** clique duas vezes em `FGA Multibox.exe`.
- **Sem o .exe:** instale o Python 3.10+ e use `abrir-sem-exe.bat`.
- Precisa do Google Chrome ou Microsoft Edge (a interface abre numa janela própria dele). Nada é instalado além do Python.
- No LDPlayer, ative: Configurações > Outras configurações > Depuração ADB > **Abrir conexão local**.
- Guia para quem vai usar no dia a dia: `Guia FGA Multibox.pdf` (também na aba "Como usar" do programa).

O console do LDPlayer exige administrador: o programa pede essa permissão sozinho ao abrir (aviso do Windows, é só clicar em "Sim").

## Ir até a quest (novo na 1.3)
No painel, passo 3: escolha Seção (Main Record 1), Mundo (Fuyuki) e Quest, e a janela. O programa toca na tela do jogo (tela inicial > Main Record 1 > rola a lista > Fuyuki > ponto do mapa > cartão da quest) e, no fim, aperta o play do FGA se o botão estiver marcado.
Os nomes vêm da wiki do FGO e de prints do jogo NA; as **posições dos toques foram estimadas de prints**, ainda sem teste real. Use "Ajustar pontos…" para corrigir qualquer uma (captura a tela, clique no lugar certo, "Testar toque"). Só X-A tem o subtítulo confirmado pela tela do jogo; X-B vem de um walkthrough; os demais ficam só com o nome do ponto.
Use com o jogo parado na tela inicial e o vigia desligado.

## Publicar versões e atualização automática (GitHub)
Repositório: https://github.com/nyoffxiv/FateBox (público).
1. Primeira vez: dentro da pasta do projeto, `git init`, `git add .`, `git commit -m "FGA Multibox 1.3.0"`, `git branch -M main`, `git remote add origin https://github.com/nyoffxiv/FateBox.git`, `git push -u origin main`. Confira com `git status` que o `config.json` não aparece (ele guarda tokens e está no `.gitignore`).
2. Para lançar uma versão: aumente `__version__` em `fga_multibox/__init__.py`, faça commit e push, depois `git tag v1.3.1` e `git push origin v1.3.1` (a tag precisa ser igual à versão com um "v" na frente).
3. O GitHub Actions (`.github/workflows/release.yml`) roda os testes, gera `FGA-Multibox.exe` e o `.sha256` e cria a Release sozinho.
4. O programa consulta a última Release ao abrir (dá para desligar em Configurações) e mostra um aviso no painel. "Atualizar agora" baixa o .exe, confere o SHA-256, troca o arquivo e reabre. Só atualiza com o vigia desligado e depois de a pessoa confirmar. A atualização automática só funciona no .exe; rodando pelo Python, o aviso aponta para a página da Release.
As configurações (`config.json`) ficam ao lado do .exe e não são tocadas.

## Gerar o .exe à mão (no Windows)
1. Instale o Python 3.10+ (marque "Add to PATH").
2. Dê dois cliques em `gerar-exe.bat`. O arquivo sai em `dist\FGA Multibox.exe`.

O .exe não é assinado: o antivírus pode reclamar (falso positivo comum em programas feitos com PyInstaller). Gerando você mesmo, o risco é menor.
As configurações (`config.json`) e o registro (`fga-multibox.log`) ficam na mesma pasta do .exe.

## Registros e relatório de erros
- `fga-multibox.log`: tudo que o programa faz. `fga-multibox-erros.log`: só os erros, com o trecho do código onde aconteceram (inclusive erros que ninguém tratou).
- Em Configurações > Ajuda e registros, "Gerar relatório de erros" cria `relatorios\relatorio-AAAAMMDD-HHMMSS.zip` (resumo, atividade recente, registros e configuração **sem** tokens/webhook) e abre a pasta. Mantém os 10 mais recentes.
- Quando acontece um erro inesperado, o programa avisa na tela e sugere gerar o relatório.

## Modo demonstração
`python -m fga_multibox --demo` (ou `--demo-fast`) abre com instâncias de mentira, para ver a interface sem LDPlayer.

## Segurança
O programa serve a interface só em 127.0.0.1, com chave aleatória por execução, checagem de Host e CSP. Fecha sozinho após 10 min sem uso (se o vigia estiver desligado).

## Ainda não testado em hardware real
Comandos do LDPlayer/ADB, leitura de memória no Windows e o comportamento do FGA depois que o Fate é fechado à força. Use "Testar recuperação" numa janela para confirmar este último.

## Testes
`python -m pytest`
