# FC 26 + FCM 26 — Automação e Proteção do Mod

Suíte de automação em Python (+ PowerShell) para proteger uma instalação modada do EA SPORTS FC 26 contra os três problemas que mais quebram esse tipo de setup: **atualizações da Steam** que corrompem a integração do mod, **configuração de mods perdida** entre sessões, e **inconsistências de permissão NTFS** na pasta de instalação.

Este documento mostra o processo real de construção, com prints de cada etapa.

---

## 1. Sistema de Backup e Snapshots

O núcleo da proteção: antes de cada sessão, o script verifica a integridade dos arquivos rastreados e mantém um snapshot do último estado "bom conhecido" — restaurável a qualquer momento, sem depender de reinstalar o mod do zero.

![Snapshots e backups](FC26_GitHub_Doc/images/01-snapshots-backups.png)

Também existe um modo isolado, `--somente-backup`, pra capturar um snapshot sem precisar abrir o jogo — útil antes de qualquer operação arriscada (ex.: desinstalar o patch do mod):

![Flag --somente-backup](FC26_GitHub_Doc/images/02-flag-somente-backup.png)

## 2. Diagnóstico de Locks e Permissões

Um dos problemas mais persistentes do processo: erros intermitentes de `PermissionError`, mesmo sem nenhum programa aparentemente travando o arquivo. Pra separar "processo com handle aberto" de "permissão sendo resetada por fora", foi construído um monitor em PowerShell baseado no `handle.exe` (Sysinternals) que fica de olho no arquivo crítico e registra, com timestamp, qual processo (se algum) está com ele aberto:

![Script de monitoramento de locks](FC26_GitHub_Doc/images/03-monitor-file-lock.png)

## 3. Automação em Execução

O launcher rodando de ponta a ponta: checagem de permissões, integridade, garantia de mods aplicados, e abertura do jogo.

![Automação sendo executada](FC26_GitHub_Doc/images/04-automacao-executando.png)

Ao fechar o jogo, o script pergunta se a sessão rodou bem — só em caso positivo o snapshot "bom conhecido" é atualizado, nunca a partir de um estado potencialmente quebrado:

![Confirmação pós-jogo](FC26_GitHub_Doc/images/05-pos-jogo-fechado.png)

## 4. Identidade Visual — Fontes Customizadas

Fase de polimento da interface gráfica (Tkinter): localizar e carregar a tipografia usada pela EA no FC 26 diretamente em tempo de execução, sem instalar nada no sistema.

![Buscando a fonte do projeto](FC26_GitHub_Doc/images/06-buscando-fonte.png)

Múltiplos pesos carregados dinamicamente, cada um mapeado a um papel na interface (título, subtítulo, botões):

![Fontes carregadas](FC26_GitHub_Doc/images/07-fontes-carregadas.png)

Com fallback automático para fontes nativas do Windows quando um arquivo específico não está disponível — a interface nunca quebra por causa disso:

![Mapeamento com fallback Segoe UI](FC26_GitHub_Doc/images/08-fallback-segoe.png)

## 5. Ícone Personalizado

Conversão de uma captura de tela em ícone `.ico` (256×256) via PowerShell (`System.Drawing`), pra dar identidade própria ao executável final.

![Convertendo imagem em ícone](FC26_GitHub_Doc/images/09-convertendo-icone.png)

| Antes | Processo | Depois |
|---|---|---|
| ![Ícone antes](FC26_GitHub_Doc/images/10-icone-antes.png) | ![Processo de conversão](FC26_GitHub_Doc/images/11-icone-processo.png) | ![Ícone depois](FC26_GitHub_Doc/images/12-icone-depois.png) |

## 6. Resultado Final

O objetivo real de tudo isso: o jogo modado rodando de forma estável, com times/ligas customizadas (Blumenau x Joinville) carregando sem crash.

![Resultado final — jogo rodando com os mods aplicados](FC26_GitHub_Doc/images/13-resultado-final.jpeg)

---

## Sobre o projeto

Scripts principais:
- `Inicia_FC26.py` — launcher de proteção (integridade, permissões, mods, snapshot)
- `Restaura_Instalacao_FC26.py` — restauração forçada a partir de qualquer snapshot salvo
- `FC26_Launcher_GUI.py` — interface gráfica (Tkinter) sobre os dois scripts acima
- `Monitor_FileLock.ps1` — diagnóstico de locks de arquivo via Sysinternals `handle.exe`

Para o relatório técnico completo (problemas enfrentados, causa raiz e solução de cada um), veja [`Relatorio_Tecnico_FC26_Automacao.md`](FC26_GitHub_Doc/Relatorio_Tecnico_FC26_Automacao.md).

> **Nota:** a pasta `fonts/` (tipografia CruyffSans usada pela interface) não é publicada neste repositório por não ter licença de redistribuição — ela é de propriedade da EA e usada apenas localmente. Para rodar o projeto com a identidade visual completa, adicione seus próprios arquivos de fonte em `fonts/` (o launcher já tem fallback automático para fontes nativas do Windows caso a pasta não exista).
