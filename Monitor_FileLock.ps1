# Monitor_FileLock.ps1
# Fica de olho em um arquivo especifico e registra, com timestamp, qual
# processo (nome + PID) esta com um handle aberto nele -- e quando esse
# handle aparece/some. Usa o handle.exe da Sysinternals (Microsoft), que
# so CONSULTA o sistema por handles abertos -- ele nao abre o arquivo-alvo,
# entao nunca aparece como "em uso" por causa do proprio monitor.
#
# Uso:
#   1) Baixe handle.exe em: https://learn.microsoft.com/sysinternals/downloads/handle
#   2) Coloque em C:\FC26_Automacao\tools\handle.exe (ou ajuste -HandleExe)
#   3) Abra PowerShell como Administrador e rode:
#      .\Monitor_FileLock.ps1
#   4) Deixe rodando numa janela separada enquanto usa o FIFA Mod Manager/joga.
#      Ctrl+C pra parar.
#
# O log fica em C:\FC26_Automacao\logs\monitor_filelock_<data>.log -- so
# grava uma linha nova quando o ESTADO muda (livre -> travado -> livre),
# nao fica repetindo a cada checagem, pra ficar facil de ler depois.

param(
    [string]$TargetFile = "C:\Program Files (x86)\Steam\steamapps\common\FC 26\FCM 26\FIFA Mod Manager.json",
    [string]$HandleExe = "C:\FC26_Automacao\tools\handle.exe",
    [int]$IntervalSeconds = 2
)

$logDir = "C:\FC26_Automacao\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir ("monitor_filelock_{0}.log" -f (Get-Date -Format "yyyyMMdd"))

function Write-Log {
    param([string]$Msg)
    $line = "{0}`t{1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg
    Write-Host $line
    Add-Content -Path $logFile -Value $line
}

if (-not (Test-Path $HandleExe)) {
    Write-Host "Nao achei o handle.exe em: $HandleExe" -ForegroundColor Red
    Write-Host "Baixe em: https://learn.microsoft.com/sysinternals/downloads/handle" -ForegroundColor Yellow
    Write-Host "Extraia o handle.exe (ou handle64.exe) pra esse caminho, ou rode com -HandleExe apontando pro lugar certo."
    exit 1
}

if (-not (Test-Path $TargetFile)) {
    Write-Host "Aviso: o arquivo-alvo nao existe agora ($TargetFile) -- vou monitorar mesmo assim." -ForegroundColor Yellow
}

Write-Log "=== Monitor iniciado ==="
Write-Log "Alvo: $TargetFile"
Write-Log "Checando a cada $IntervalSeconds segundo(s). Ctrl+C pra parar."

$lastState = "<inicio>"

while ($true) {
    $output = & $HandleExe -accepteula -nobanner -u $TargetFile 2>$null

    if (-not $output -or ($output -join "`n") -match "No matching handles found") {
        $state = "LIVRE"
    } else {
        # Linhas de handle encontrado tem o formato:
        #   nomedoprocesso.exe   pid: 1234   idusuario   tipo: File   4A0: caminho
        $hits = $output | Where-Object { $_ -match "pid:\s*(\d+)" }
        if ($hits) {
            $state = ($hits -join " | ").Trim()
        } else {
            $state = "LIVRE"
        }
    }

    if ($state -ne $lastState) {
        if ($state -eq "LIVRE") {
            Write-Log "[LIVRE] Nenhum processo com handle aberto no arquivo agora."
        } else {
            Write-Log "[TRAVADO] $state"
        }
        $lastState = $state
    }

    Start-Sleep -Seconds $IntervalSeconds
}
