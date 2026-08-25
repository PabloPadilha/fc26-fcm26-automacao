# Relatório Técnico de Atividades e Suporte

## 1. Visão Geral do Escopo

O trabalho consistiu no desenvolvimento e endurecimento (*hardening*) iterativo de uma suíte de automação em Python para proteger uma instalação modada do jogo EA SPORTS FC 26 (mod FCM 26, gerenciado via FIFA Mod Manager e FC Live Editor) contra três classes recorrentes de falha: atualizações da Steam que corrompem a integração do mod, configuração de mods perdida entre sessões, e inconsistências de permissão NTFS na pasta de instalação. O escopo evoluiu de um script único de inicialização para um conjunto de artefatos independentes — launcher de proteção, restaurador de emergência, interface gráfica, ferramenta de diagnóstico de handles de arquivo e empacotamento em executável —, complementado por trabalho de suporte em PowerShell para gestão de ACL, política de execução de scripts e identidade visual da aplicação, construído e corrigido em ciclos curtos de teste-em-produção com o usuário.

## 2. Tecnologias e Ferramentas Envolvidas

- **Linguagem principal:** Python 3.12
- **Bibliotecas Python:** `pathlib`, `subprocess`, `shutil`, `hashlib`, `json`, `logging`, `argparse`, `psutil`, `requests`, `tkinter` (+ `tkinter.font`, `tkinter.messagebox`), `ctypes`
- **Empacotamento:** PyInstaller (`--onefile --windowed`)
- **Shell/SO:** Windows PowerShell (incluindo execução com `-ExecutionPolicy Bypass`), `cmd.exe`, utilitários nativos `takeown` e `icacls` (gestão de ACL/NTFS)
- **Diagnóstico:** Sysinternals `handle.exe` (Microsoft), script PowerShell de monitoramento contínuo de handles de arquivo
- **APIs do Windows:** `ShellExecute` (via `os.startfile`), `AddFontResourceExW` (via `ctypes`), `GetMpComputerStatus`/`Get-NetFirewallRule` (via PowerShell), `System.Drawing` (.NET, via PowerShell) para conversão de imagem, `[Environment]::GetFolderPath` para resolução de pastas especiais
- **Software de terceiros envolvido no ecossistema:** Steam (cliente e verificação de integridade), FIFA Mod Manager, FC 26 Live Editor (`xAranaktu`), FCM Mod Launcher
- **Formato de dados:** JSON (arquivos de configuração do Mod Manager e `mods.json`), ACF (manifesto de build da Steam)
- **Ativos externos:** fonte tipográfica proprietária Cruyff Sans (EA SPORTS / fundição F37, uso local sem redistribuição)

## 3. Atividades Realizadas e Soluções Implementadas

### 3.1 `Inicia_FC26.py` — launcher de proteção
- Verificação de integridade pré-voo via manifesto de hashes SHA-256 dos arquivos rastreados (pasta do mod, `FIFAModData`, configurações de usuário), com exclusão deliberada de diretórios gerenciados pela Steam (`Core`, `Data`, `Patch`, etc.).
- Detecção de atualização da Steam via leitura do campo `buildid` no `appmanifest_<appid>.acf`, sem dependência de chave de API.
- Sistema de snapshot/backup com: rotação automática (mantém apenas o mais recente), fallback para discos secundários (D:/E:) quando o disco primário não tem espaço, e verificação de espaço livre antes de iniciar a cópia.
- Restauração automática de arquivos divergentes a partir do último snapshot íntegro, antes de permitir a abertura do jogo.
- Garantia de configuração do Mod Manager: esvaziamento do `UpdateCheckUri` e reaplicação automática de `AppliedMods` (a partir de uma lista capturada de sessão bem-sucedida ou de uma lista padrão), com verificação pós-escrita por releitura do arquivo.
- Detecção e bloqueio ativo de processos conhecidos por travar arquivos de configuração (`FIFA Mod Manager.exe`, `Launcher.exe`, `notepad.exe`, `notepad++.exe`), com espera interativa até liberação.
- Portão de permissões (`ensure_permissions`) executado como pré-requisito antes de qualquer backup, abertura de jogo ou atualização pós-sessão: reparo recursivo de ACL/posse em `steamapps\common` seguido de verificação real de escrita (arquivo-canário).
- Autorreparo de permissão pontual (arquivo único) como camada adicional em todas as operações de leitura, escrita, cópia de backup e restauração.
- Escrita atômica de JSON (arquivo temporário + `os.replace`) para eliminar corrupção por escrita concorrente.
- Sistema de logging estruturado em arquivo (`logs/fc26_launcher_<data>.log`) com níveis DEBUG/INFO/WARNING/ERROR, substituindo os `print()` originais.
- Modo `--somente-backup` para captura de snapshot sem abertura do jogo.

### 3.2 `Restaura_Instalacao_FC26.py` — restauração de emergência
- Localização de snapshots em todos os discos configurados (primário + fallback).
- Restauração forçada e completa a partir do snapshot escolhido, com confirmação explícita do usuário.

### 3.3 `FC26_Launcher_GUI.py` — interface gráfica
- Front-end em `tkinter` com três ações (Iniciar o jogo / Fazer backup / Restaurar instalação), delegando a execução real aos scripts de console (preservando os fluxos interativos já validados).
- Confirmação dupla obrigatória para as ações de backup e restauração.
- Correção de resolução de caminho para compatibilidade com PyInstaller `--onefile` (`sys.executable` em vez de `__file__` quando `sys.frozen`).
- Mecanismo genérico de carregamento de fonte `.ttf` local em tempo de execução, por papel de UI (título/subtítulo/botão/rodapé), sem instalação no sistema nem empacotamento do arquivo de fonte.
- Ajustes finais de UX: janela redimensionável, dimensão fixa inicial, título customizado, abertura de console em modo minimizado com limpeza de banner.

### 3.4 `Monitor_FileLock.ps1` — diagnóstico de causa raiz
- Script PowerShell que consulta (sem abrir) o arquivo de configuração alvo via `handle.exe`, registrando mudanças de estado (livre/travado) com timestamp, processo e PID, para diferenciar bloqueio por processo de bloqueio por permissão.
- Execução liberada pontualmente via `-ExecutionPolicy Bypass`, contornando a política padrão do Windows que impede scripts `.ps1` não assinados sem alterar a política do sistema de forma permanente.

### 3.5 Mapeamento do `mods.json` e ordem de aplicação
- Extração da ordem e nomenclatura exata dos arquivos `.fifamod` a partir do `mods.json`, convertida para um array Python usado como lista padrão de fallback em `AppliedMods` — preservando a sequência de aplicação da interface do FIFA Mod Manager e garantindo correspondência literal de string (nome + versão).

### 3.6 Geração de ícone da aplicação
- Conversão de uma captura de tela (`fc26.png`) para `.ico` (256×256) via PowerShell, usando a classe `System.Drawing` do .NET, para uso como ícone do executável/pasta.
- Resolução dinâmica do diretório da Área de Trabalho via `[Environment]::GetFolderPath("Desktop")`, em vez da variável de ambiente estática `$env:USERPROFILE\Desktop`.

## 4. Problemas Enfrentados e Diagnósticos

| # | Sintoma | Causa Raiz | Solução Aplicada |
|---|---|---|---|
| 1 | `appmanifest não encontrado` mesmo com o arquivo existindo | `steam_appid.txt` continha um byte nulo (`\x00`) após a quebra de linha; `.strip()` não remove esse caractere, corrompendo o caminho construído | Extração do AppID via regex (`\d+`), robusta a qualquer conteúdo extra no arquivo |
| 2 | `UpdateCheckUri` nunca era removido apesar do script "confirmar" sucesso | Sanitização apontava para `FIFA Mod Manager FC26.json` (arquivo errado, menor); o campo real está em `FIFA Mod Manager.json` | Unificação da leitura/escrita num único ponto (`ensure_mod_manager_config`), corrigindo o arquivo-alvo |
| 3 | `AppliedMods` retornava vazio entre sessões, causando crash do jogo ao carregar saves com conteúdo modado | Combinação de: perfil resetado pela própria ferramenta, ausência de captura de estado bom anterior, e falhas de leitura não tratadas | Mecanismo de três camadas: captura de lista boa pós-sessão confirmada → fallback para lista padrão configurada → verificação pós-escrita por releitura |
| 4 | `FIFA Mod Manager.json` corrompido a ponto de não abrir na própria ferramenta | Escrita concorrente entre o script e a aplicação (Notepad++ aberto no arquivo durante gravação) | Recuperação manual via `.bak`; implementação de escrita atômica (arquivo temporário + `os.replace`) para prevenir recorrência |
| 5 | `PermissionError [Errno 13]` intermitente e recorrente no mesmo arquivo, mesmo sem processo aparente travando-o | Multifatorial: processos com o arquivo aberto (confirmado em parte dos casos) e reforço de ACL por mecanismo não identificado (suspeita: anti-cheat), confirmado por monitoramento com `handle.exe` mostrando o arquivo livre em momentos de falha | Defesa em camadas: bloqueio ativo de processos conhecidos, autorreparo pontual (`takeown`/`icacls` no arquivo) em todo ponto de I/O, e reparo recursivo completo como pré-requisito de cada etapa sensível |
| 6 | Snapshots de ~70 GB cada, sem rotina de limpeza, quase esgotando o disco (103 GB livres) | Ausência de política de retenção; poda executada *depois* da criação do novo snapshot, exigindo espaço para N+1 cópias simultâneas | Rotina de limpeza que mantém apenas o snapshot mais recente, executada *antes* da cópia; fallback automático para discos secundários; checagem de espaço livre pré-cópia |
| 7 | `FC26.exe` encerrando ~3 segundos após abertura, sem chegar a injetar o Live Editor | Causa raiz real: 23 arquivos corrompidos na pasta `Patch\` do jogo (fora do escopo gerenciado pelo mod), incluindo `cas_04.cas` ausente | Verificação de integridade dos arquivos do jogo pela própria Steam |
| 8 | `OSError: [WinError 740] A operação solicitada requer elevação` ao abrir o FCM Mod Launcher | `subprocess.Popen` usa `CreateProcess`, que não negocia o manifesto `requireAdministrator` do executável-alvo mesmo com o processo pai elevado | Substituição por `os.startfile` (usa `ShellExecute`, que negocia a elevação corretamente) |
| 9 | GUI empacotada não localizava os scripts (`Não achei ...\_MEI0000xxxx\Inicia_FC26.py`) | Sob PyInstaller `--onefile`, `__file__` aponta para a pasta temporária de extração, recriada a cada execução | Uso de `sys.executable` (caminho real do `.exe`) quando `sys.frozen` é verdadeiro |
| 10 | `Save failed` / `IOException` ao salvar configurações do Mod Manager; pasta `FIFAModData` travada para exclusão | Herança de permissão restritiva em `Program Files (x86)` combinada a bloqueio de link simbólico dentro de `FIFAModData` | Reset de propriedade (`takeown`) e concessão explícita de controle total via `icacls`, seguidos de exclusão forçada da pasta de dados temporários do mod manager |
| 11 | `icacls` falhava ao conceder permissão ao grupo `Users` | Windows em Português (Brasil) registra o grupo de segurança nativo sob o nome `Usuários`, não `Users` | Ajuste do parâmetro do comando para `Usuários:(OI)(CI)F` |
| 12 | Download da fonte Cruyff Sans bloqueado (ex.: link do Yandex Disk removido) | Fonte comercial de uso exclusivo da EA SPORTS (comissionada à fundição F37); redistribuição de terceiros viola termos de uso e é sistematicamente removida | Carregamento do `.ttf` local (já em posse do usuário) diretamente em memória via `AddFontResourceExW`, sem redistribuição do arquivo; fallback para famílias nativas do Windows quando o arquivo não está disponível |
| 13 | `PSSecurityException` ao executar `Monitor_FileLock.ps1` | `ExecutionPolicy` padrão do Windows bloqueia execução de scripts `.ps1` não assinados | Execução pontual com a flag `-ExecutionPolicy Bypass` |
| 14 | `FileNotFoundException` ao gerar o ícone `.ico` a partir da captura de tela | `$env:USERPROFILE\Desktop` não refletia o caminho real, pois a Área de Trabalho estava sincronizada via OneDrive (`...\OneDrive\Área de Trabalho`) | Substituição por `[Environment]::GetFolderPath("Desktop")`, que resolve o caminho real independentemente da sincronização em nuvem |

## 5. Artefatos de Código e Comandos-Chave

**Extração robusta do AppID (Problema #1):**
```python
match = re.search(r"\d+", raw)
app_id = match.group(0) if match else ""
```

**Escrita atômica de JSON (Problema #4):**
```python
def atomic_write_json(path: Path, data: dict):
    tmp_path = path.with_suffix(path.suffix + ".tmp_write")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, path)
```

**Reparo recursivo de permissões, executado como pré-requisito (Problema #5):**
```powershell
takeown /f $path /r /d Y
icacls $path /reset /t /c /l /q
icacls $path /grant "Administradores:(OI)(CI)F" /t /c /q
icacls $path /grant "Todos:(OI)(CI)F" /t /c /q
icacls $path /grant "Usuários:(OI)(CI)F" /t /c /q
icacls $path /grant "$($env:USERNAME):(OI)(CI)F" /t /c /q
```

**Abertura correta de executável com manifesto de elevação (Problema #8):**
```python
os.startfile(str(MOD_LAUNCHER_EXE), cwd=str(MOD_LAUNCHER_EXE.parent))
```

**Resolução de caminho compatível com PyInstaller `--onefile` (Problema #9):**
```python
if getattr(sys, "frozen", False):
    SCRIPT_DIR = Path(sys.executable).resolve().parent
else:
    SCRIPT_DIR = Path(__file__).resolve().parent
```

**Monitoramento de handle de arquivo sem interferir no lock (diagnóstico do Problema #5):**
```powershell
$output = & $HandleExe -accepteula -nobanner -u $TargetFile 2>$null
```

**Comando de empacotamento (PyInstaller):**
```
pyinstaller --onefile --windowed --name FC26_Launcher FC26_Launcher_GUI.py
```

**Execução de script PowerShell não assinado (Problema #13):**
```powershell
powershell -ExecutionPolicy Bypass -File .\Monitor_FileLock.ps1
```

**Resolução dinâmica da Área de Trabalho, independente de OneDrive (Problema #14):**
```powershell
$desktopPath = [Environment]::GetFolderPath("Desktop")
```

**Conversão de imagem para ícone via .NET (Seção 3.6):**
```powershell
Add-Type -AssemblyName System.Drawing
$bitmap = New-Object System.Drawing.Bitmap "fc26.png"
$icon = [System.Drawing.Icon]::FromHandle($bitmap.GetHicon())
$fileStream = [System.IO.File]::Create("fc26.ico")
$icon.Save($fileStream)
$fileStream.Close()
```

