"""
Inicia_FC26.py
Launcher de proteção para FC 26 + FCM 26.

Filosofia: em vez de tentar BLOQUEAR a atualização da Steam (pouco confiável,
já que o handshake acontece dentro do processo da própria Steam), o script
DETECTA quando algo mudou (arquivo alterado pela Steam, buildid diferente) e
RESTAURA automaticamente a partir do último snapshot que se sabe que funcionava
- sempre antes de você abrir o jogo, nunca depois.

Fluxo:
  1) Pré-voo: confere buildid + integridade dos arquivos rastreados.
     Se houver divergência, restaura do último snapshot bom e avisa.
  2) Abre o "FCM Mod Launcher.exe" (o fluxo manual continua igual: você clica
     em Configurar e Jogar / Launch / Continuar na Steam).
  3) Monitora o processo do jogo até ele fechar.
  4) Pergunta se rodou bem. Só em caso positivo, atualiza o snapshot "bom
     conhecido" (backup + manifesto de hashes).
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psutil
import requests

# ======================================================================
# CONFIGURAÇÃO — confira estes caminhos antes de rodar pela primeira vez
# ======================================================================

GAME_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\FC 26")
MOD_DIR = GAME_DIR / "FCM 26"
FIFAMODDATA_DIR = GAME_DIR / "FIFAModData"
MOD_LAUNCHER_EXE = GAME_DIR / "FCM Mod Launcher.exe"
GAME_EXE_NAME = "FC26.exe"

# Pasta onde fica o Squad importado (só "settings", não a pasta EA SPORTS FC 26
# inteira — o resto dali são CrashDumps/Screenshots/replays/cache que mudam a
# cada sessão e não têm nada a ver com o mod).
SETTINGS_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "EA SPORTS FC 26" / "settings"

APP_ID_FILE = GAME_DIR / "steam_appid.txt"
# .../steamapps/common/FC 26 -> sobe 2 níveis para achar .../steamapps
STEAMAPPS_DIR = GAME_DIR.parents[1]
COMMON_DIR = GAME_DIR.parent  # .../steamapps/common — todos os jogos instalados

# Pasta onde o script guarda seus próprios dados (ao lado do .py)
SCRIPT_DIR = Path(__file__).resolve().parent
BACKUP_ROOT = SCRIPT_DIR / "backups"
STATE_FILE = SCRIPT_DIR / "state" / "manifest.json"
LOG_DIR = SCRIPT_DIR / "logs"

# Snapshots são grandes (dezenas de GB, dependendo do que o mod grava em
# FIFAModData) — por isso guardamos só o mais recente (cleanup_old_snapshots
# sempre remove tudo que não for o snapshot atual, em todos os discos).

# Se o disco onde fica BACKUP_ROOT não tiver espaço suficiente (mesmo depois
# de limpar snapshots antigos), tenta esses discos na ordem, em caráter de
# emergência. Ajuste pros discos reais da sua máquina.
FALLBACK_BACKUP_ROOTS = [
    Path(r"D:\FC26_Backups_Emergencia"),
    Path(r"E:\FC26_Backups_Emergencia"),
]

# Margem de segurança sobre o tamanho estimado, pra não cortar em cima da hora.
DISK_SPACE_BUFFER = 1.10

# Config principal do FIFA Mod Manager — tem o UpdateCheckUri E o AppliedMods
# no MESMO arquivo (confirmado no conteúdo real). "FIFA Mod Manager FC26.json"
# é um arquivo diferente e menor, só com LiveEditorConfig — não usado por
# este script hoje, mas o caminho fica documentado aqui caso precise no futuro.
FIFA_MOD_MANAGER_JSON = MOD_DIR / "FIFA Mod Manager.json"
FIFA_MOD_MANAGER_FC26_JSON = MOD_DIR / "FIFA Mod Manager FC26.json"  # não usado atualmente
MOD_MANAGER_GAME_KEY = "FC26"

# Lista "de fábrica" de mods aplicados, na ordem certa (com nome do arquivo e
# versão, como o FIFA Mod Manager espera em AppliedMods). Usada como fallback
# SÓ quando ainda não existe nenhuma lista capturada de uma sessão real que
# funcionou (ver capture_known_good_applied_mods) — assim nunca ficamos sem
# um "AppliedMods" pra restaurar, mesmo na primeira vez.
DEFAULT_APPLIED_MODS = [
    {"Name": "FCM 26 Cantos Jogadores.fifamod", "Version": "V4.1_(06-08-2026)"},
    {"Name": "FCM 26 Hino Clubes.fifamod", "Version": "V4.1_(06-08-2026)"},
    {"Name": "PLACAR.fifamod", "Version": "1.0"},
    {"Name": "LOGO.fifamod", "Version": "1.0"},
    {"Name": "Patch FCM 26 parte 1.fifamod", "Version": "V4.1_(06-08-2026)"},
    {"Name": "Patch FCM 26 parte 2.fifamod", "Version": "V4.1_(06-08-2026)"},
    {"Name": "Patch FCM 26 FIX.fifamod", "Version": "V4.1_(06-08-2026)"},
    {"Name": "Addon - Scoreboards Extras.fifamod", "Version": "V1.1_(06-08-2026)"},
    {"Name": "FCM 26  Narração-SOMENTE NARRADOS NOME DE CLUBES.fifamod", "Version": "V4.1_(06-08-2026)"},
]

# ======================================================================
# LOGGING — grava tudo em arquivo (SCRIPT_DIR/logs) além do terminal
# ======================================================================

log = logging.getLogger("fc26")


def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"fc26_launcher_{datetime.now().strftime('%Y%m%d')}.log"

    log.setLevel(logging.DEBUG)
    log.handlers.clear()

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter("%(asctime)s\t%(levelname)s\t%(message)s"))

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter("%(message)s"))

    log.addHandler(file_handler)
    log.addHandler(console_handler)
    log.debug(f"Log iniciado em {log_file}")

# Arquivos na RAIZ do jogo que são grandes e NUNCA são tocados pelo mod —
# excluídos do backup pra não gastar espaço à toa. Ajuste se precisar.
ROOT_EXCLUDE = {
    "FC26_Showcase.exe",
    "FC26_Trial.exe",
    "EAAntiCheat.Installer.exe",
    "EAAntiCheat.GameServiceLauncher.exe",
    "EAAntiCheat.GameServiceLauncher.dll",
}

# ======================================================================
# UTILITÁRIOS DE BASE
# ======================================================================


def get_steam_appid() -> str:
    try:
        if APP_ID_FILE.exists():
            raw = APP_ID_FILE.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r"\d+", raw)
            if match:
                app_id = match.group(0)
                log.info(f"[+] AppID lido de {APP_ID_FILE}: {app_id!r} (bruto: {raw!r})")
                return app_id
            log.warning(f"[!] steam_appid.txt não tem nenhum dígito reconhecível: {raw!r}")
    except Exception as e:
        log.warning(f"[!] Erro ao ler steam_appid.txt: {e}")
    log.warning("[!] Não consegui ler o AppID real — confira o caminho do jogo na configuração.")
    return ""


# Preenchido em main(), depois do logging já estar configurado (ver
# initialize_app_id()) — assim as mensagens de log dessa leitura não se
# perdem por rodar antes de qualquer handler existir.
APP_ID = ""


def initialize_app_id():
    global APP_ID
    APP_ID = get_steam_appid()


def check_internet_connection() -> bool:
    try:
        requests.get("https://1.1.1.1", timeout=3)
        return True
    except requests.RequestException:
        log.warning("[!] Sem conexão com a internet — seguindo em modo offline.")
        return False


def get_installed_buildid() -> str:
    """Lê o buildid atual instalado direto do appmanifest da Steam.
    Não depende de API key nenhuma — é a forma correta de saber se a Steam
    trocou os arquivos do jogo sem você ter mandado."""
    if not APP_ID:
        return ""
    acf_path = STEAMAPPS_DIR / f"appmanifest_{APP_ID}.acf"
    if not acf_path.exists():
        log.warning(f"[!] appmanifest não encontrado em: {str(acf_path)!r}")
        log.warning(f"    (STEAMAPPS_DIR={str(STEAMAPPS_DIR)!r}, APP_ID={APP_ID!r})")
        return ""
    try:
        content = acf_path.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'"buildid"\s+"(\d+)"', content)
        if match:
            return match.group(1)
    except Exception as e:
        log.warning(f"[!] Erro ao ler appmanifest: {e}")
    return ""


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ======================================================================
# RASTREIO DE ARQUIVOS (o que consideramos "a instalação do mod")
# ======================================================================


# Bases rastreadas: rótulo -> (pasta base, recursivo?)
# "game_root" é só os arquivos soltos na raiz (não recursivo, e sem entrar em
# Core/Data/Patch/Scripts/Support/x64 — conteúdo puro da Steam, gigante e
# nunca tocado pelo mod). As demais são recursivas.
TRACK_BASES = {
    "game_root": (GAME_DIR, False),
    "mod": (MOD_DIR, True),
    "fifamoddata": (FIFAMODDATA_DIR, True),
    "settings": (SETTINGS_DIR, True),
}


def collect_tracked_files() -> list[tuple[str, Path, Path]]:
    """Retorna tuplas (rótulo_da_base, caminho_absoluto, caminho_relativo_à_base)
    para todo arquivo rastreado, através de todas as bases configuradas."""
    tracked: list[tuple[str, Path, Path]] = []

    for label, (base, recursive) in TRACK_BASES.items():
        if not base.exists():
            continue
        if not recursive:
            for item in base.iterdir():
                if item.is_file() and item.name not in ROOT_EXCLUDE:
                    tracked.append((label, item, Path(item.name)))
        else:
            for root, _dirs, files in os.walk(base):
                for name in files:
                    abs_path = Path(root) / name
                    tracked.append((label, abs_path, abs_path.relative_to(base)))

    return tracked


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning(f"[!] Estado corrompido, ignorando: {e}")
    return {}


def save_state(state: dict):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(STATE_FILE, state)


def atomic_write_json(path: Path, data: dict):
    """Escreve JSON de forma atômica: grava tudo num arquivo temporário do
    lado e só troca pelo original no final, com os.replace (atômico no
    Windows dentro do mesmo disco). Evita que uma escrita nossa colida
    com o próprio Mod Manager escrevendo ao mesmo tempo e corrompa o
    arquivo pela metade — o pior caso vira 'a troca não aconteceu', nunca
    'o arquivo ficou pela metade'."""
    tmp_path = path.with_suffix(path.suffix + ".tmp_write")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.replace(tmp_path, path)
    except PermissionError:
        if attempt_permission_repair(path):
            os.replace(tmp_path, path)
        else:
            raise


def attempt_permission_repair(path: Path) -> bool:
    """Último recurso quando um PermissionError persiste mesmo sem nenhum
    programa conhecido travando o arquivo — o padrão observado é o anti-cheat
    reforçando ACLs na pasta durante a sessão de jogo. Roda takeown + icacls
    no arquivo (equivalente ao que vem sendo feito manualmente). Exige que
    o script esteja rodando como Administrador pra funcionar; se não estiver,
    falha silenciosamente e quem chamou decide o que fazer."""
    log.warning(f"[!] Tentando autorreparo de permissão em {path.name} (takeown + icacls)...")
    user = os.environ.get("USERNAME", "")
    try:
        subprocess.run(
            ["takeown", "/f", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        result = subprocess.run(
            ["icacls", str(path), "/grant", f"{user}:F"],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode == 0:
            log.info(f"[+] Permissão de {path.name} reparada.")
            return True
        log.warning(f"[!] icacls não conseguiu ajustar {path.name}: {result.stderr.strip()}")
    except Exception as e:
        log.warning(f"[!] Autorreparo de permissão falhou: {e}")
    log.warning("    (precisa rodar o script como Administrador pra isso funcionar)")
    log.warning("    Se persistir, o reparo completo roda de novo na próxima etapa (backup/jogo/pós-jogo).")
    return False


def full_permission_repair() -> bool:
    """Reparo recursivo em TODA a pasta steamapps\\common (todos os jogos
    instalados) — mesma sequência de comandos validada manualmente. Roda
    como premissa antes de qualquer etapa sensível (ver ensure_permissions).
    Retorna True só se todos os passos terminaram sem erro."""
    user = os.environ.get("USERNAME", "")
    path = str(COMMON_DIR)

    log.info(f"=== Restaurando permissões em {path} ===")
    log.info("[*] Pode demorar — recursivo em todos os jogos instalados.\n")

    steps = [
        ("Assumindo posse (takeown /r)", ["takeown", "/f", path, "/r", "/d", "Y"]),
        ("Resetando ACLs (icacls /reset)", ["icacls", path, "/reset", "/t", "/c", "/l", "/q"]),
        ("Concedendo Controle Total a Administradores",
         ["icacls", path, "/grant", "Administradores:(OI)(CI)F", "/t", "/c", "/q"]),
        ("Concedendo Controle Total a Todos",
         ["icacls", path, "/grant", "Todos:(OI)(CI)F", "/t", "/c", "/q"]),
        ("Concedendo Controle Total a Usuários",
         ["icacls", path, "/grant", "Usuários:(OI)(CI)F", "/t", "/c", "/q"]),
        (f"Concedendo Controle Total a {user}",
         ["icacls", path, "/grant", f"{user}:(OI)(CI)F", "/t", "/c", "/q"]),
    ]

    all_ok = True
    for label, cmd in steps:
        log.info(f"[*] {label}...")
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            if result.returncode != 0:
                log.warning(f"[!] '{label}' terminou com código {result.returncode}: {result.stderr.strip()[:300]}")
                all_ok = False
            else:
                log.info(f"[+] {label} — OK")
        except Exception as e:
            log.warning(f"[!] '{label}' falhou: {e}")
            all_ok = False

    return all_ok


def verify_permissions_ok() -> bool:
    """Segunda confirmação: tenta um escrita real (canário) nos locais que
    importam, pra confirmar que a restauração realmente colou — não basta
    o comando ter 'rodado', precisa ter funcionado de fato."""
    for target_dir in (GAME_DIR, MOD_DIR):
        canary = target_dir / ".fc26_perm_check"
        try:
            canary.write_text("ok", encoding="utf-8")
            canary.unlink()
        except Exception as e:
            log.warning(f"[!] Permissão de escrita ainda falha em {target_dir}: {e}")
            return False
    return True


def ensure_permissions() -> bool:
    """Premissa antes de QUALQUER etapa sensível (backup, abrir o jogo,
    pós-jogo): restaura as permissões e só então confirma que estão OK de
    verdade. As duas confirmações precisam ser True pra seguir em frente —
    sem isso, não faz sentido tentar ler/escrever nada do mod."""
    log.info("=== Garantindo permissões antes de continuar ===")

    restaurou = full_permission_repair()
    if not restaurou:
        log.error("[XXXX] A restauração de permissões não terminou limpa (precisa rodar como Administrador).")
        return False

    permissoes_ok = verify_permissions_ok()
    if not permissoes_ok:
        log.error("[XXXX] Restauração rodou, mas as permissões ainda não estão corretas.")
        return False

    log.info("[+] Permissões restauradas e confirmadas.\n")
    return True


# ======================================================================
# BACKUP / SNAPSHOT
# ======================================================================


def all_backup_roots() -> list[Path]:
    """BACKUP_ROOT primeiro, depois os discos de emergência."""
    return [BACKUP_ROOT] + FALLBACK_BACKUP_ROOTS


def latest_snapshot_dir() -> Path | None:
    """O snapshot mais recente pode estar em qualquer um dos discos
    configurados (state guarda o caminho absoluto, não só o nome)."""
    state = load_state()
    path_str = state.get("latest_snapshot_path")
    if path_str:
        candidate = Path(path_str)
        if candidate.exists():
            return candidate
    return None


def load_valid_state() -> dict:
    """Como load_state(), mas descarta o estado se o snapshot que ele
    referencia não existe mais em disco (ex.: você apagou a pasta manualmente).
    Sem isso, o script tentaria comparar/restaurar contra um snapshot fantasma."""
    state = load_state()
    if state and state.get("manifest") and not latest_snapshot_dir():
        log.warning(
            "[!] O estado salvo aponta pra um snapshot que não existe mais em disco "
            "(provavelmente apagado manualmente). Tratando como se não houvesse "
            "snapshot anterior — um novo será criado agora."
        )
        return {}
    return state


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except Exception:
                pass
    return total


def cleanup_old_snapshots(keep_path: Path | None = None):
    """Rotina de limpeza: apaga TODO snapshot_* em TODOS os discos configurados,
    exceto keep_path (normalmente o snapshot atual, que ainda vamos precisar
    até o novo terminar). Só o mais recente importa — o resto é gasto de disco."""
    for root in all_backup_roots():
        if not root.exists():
            continue
        for candidate in root.iterdir():
            if not candidate.is_dir() or not candidate.name.startswith("snapshot_"):
                continue
            if keep_path and candidate.resolve() == keep_path.resolve():
                continue
            log.info(f"[*] Limpeza: removendo snapshot antigo {candidate}")
            shutil.rmtree(candidate, ignore_errors=True)


def _free_bytes(root: Path) -> int:
    """Espaço livre no disco de `root`. Sobe até achar uma pasta que já
    exista (o disco pode nem ter a pasta ainda)."""
    probe = root
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except Exception:
        return 0


def choose_backup_location(required_bytes: int, old_snapshot: Path | None) -> Path | None:
    """Escolhe onde criar o novo snapshot: BACKUP_ROOT primeiro, depois os
    discos de emergência, na ordem. Considera que o snapshot antigo pode ser
    apagado pra liberar espaço SE estiver no mesmo disco do candidato."""
    needed = int(required_bytes * DISK_SPACE_BUFFER)

    for root in all_backup_roots():
        free = _free_bytes(root)
        old_on_same_disk = (
            old_snapshot is not None
            and old_snapshot.exists()
            and old_snapshot.drive.upper() == root.drive.upper()
        )
        if old_on_same_disk:
            free += _dir_size_bytes(old_snapshot)

        if free >= needed:
            return root

        log.debug(
            f"Disco {root.drive or root} não tem espaço suficiente "
            f"(livre+recuperável: {free / (1024**3):.1f} GB, necessário: {needed / (1024**3):.1f} GB)"
        )

    return None


def backup_snapshot():
    """Copia todos os arquivos rastreados pra um snapshot novo e atualiza o
    manifesto/estado. Só deve ser chamado quando sabemos que o jogo está
    funcionando bem."""
    # Chokepoint único: TODO snapshot passa por aqui, então é o lugar certo
    # pra garantir que não estamos prestes a enshrinar um estado sem mods
    # aplicados como se fosse o "bom conhecido" que tudo mais vai restaurar.
    check_locking_processes()
    data = _read_mod_manager_json_with_retry()
    if data is not None:
        found = _find_active_profile(data)
        if found:
            profile_name, profile = found
            applied = profile.get("AppliedMods", [])
            if not applied:
                log.warning(f"[!] ATENÇÃO: o perfil '{profile_name}' está com 'AppliedMods' VAZIO agora.")
                log.warning("    Se você continuar, ESSE estado (sem mod nenhum) vira o novo 'snapshot bom' —")
                log.warning("    e vai ser o que o script restaura automaticamente depois. Normalmente você não quer isso.")
                resposta = input("    Tem certeza que quer criar o snapshot mesmo assim? (s/n): ").strip().lower()
                if resposta != "s":
                    log.info("[*] Snapshot cancelado — nada foi alterado.")
                    return False

    tracked = collect_tracked_files()
    total = len(tracked)

    log.info(f"[*] Estimando tamanho de {total} arquivos rastreados...")
    required_bytes = 0
    for _label, abs_path, _rel in tracked:
        try:
            required_bytes += abs_path.stat().st_size
        except Exception:
            pass
    log.info(f"[*] Tamanho estimado do snapshot: {required_bytes / (1024**3):.1f} GB")

    old_snapshot = latest_snapshot_dir()

    # Limpa qualquer snapshot órfão/antigo ANTES de escolher onde gravar
    # (libera espaço primeiro; mantém só o "latest" atual, que ainda serve
    # de rede de segurança até o novo terminar).
    cleanup_old_snapshots(keep_path=old_snapshot)

    chosen_root = choose_backup_location(required_bytes, old_snapshot)
    if chosen_root is None:
        log.error(
            f"[XXXX] SEM ESPAÇO EM DISCO em nenhum dos locais configurados para "
            f"{required_bytes / (1024**3):.1f} GB. Snapshot NÃO foi criado — "
            f"o snapshot anterior (se existir) continua valendo como rede de segurança."
        )
        return False

    if chosen_root != BACKUP_ROOT:
        log.warning(f"[!] C: sem espaço suficiente — usando disco de emergência: {chosen_root}")

    # Se o antigo está no MESMO disco escolhido e ainda não coube junto,
    # precisa apagar antes de copiar (senão não cabe).
    if (
        old_snapshot
        and old_snapshot.exists()
        and old_snapshot.drive.upper() == chosen_root.drive.upper()
        and _free_bytes(chosen_root) < required_bytes * DISK_SPACE_BUFFER
    ):
        log.info(f"[*] Liberando espaço: removendo snapshot anterior {old_snapshot.name} antes de copiar o novo.")
        shutil.rmtree(old_snapshot, ignore_errors=True)
        old_snapshot = None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snapshot_dir = chosen_root / f"snapshot_{timestamp}"
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    manifest = {}
    failed = []
    total_bytes = 0
    log.info(f"[*] Fazendo snapshot de {total} arquivos em {snapshot_dir}...")

    last_report = time.time()
    for i, (label, abs_path, rel_path) in enumerate(tracked, start=1):
        key = f"{label}/{rel_path.as_posix()}"
        dest = snapshot_dir / label / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)

        try:
            size_mb = abs_path.stat().st_size / (1024 * 1024)
        except Exception:
            size_mb = 0

        # Avisa antes de arquivos grandes, que sozinhos já demoram
        if size_mb > 50:
            log.info(f"    [{i}/{total}] copiando arquivo grande: {rel_path.name} ({size_mb:.0f} MB)...")

        copied = False
        last_error = None
        for attempt in range(3):
            try:
                shutil.copy2(abs_path, dest)
                manifest[key] = hash_file(abs_path)
                total_bytes += dest.stat().st_size
                copied = True
                break
            except PermissionError as e:
                last_error = e
                if attempt < 2:
                    time.sleep(0.7)  # pode ser um lock momentâneo (outro processo gravando)
            except Exception as e:
                last_error = e
                if attempt < 2:
                    time.sleep(0.7)

        if not copied and isinstance(last_error, PermissionError):
            if attempt_permission_repair(abs_path):
                try:
                    shutil.copy2(abs_path, dest)
                    manifest[key] = hash_file(abs_path)
                    total_bytes += dest.stat().st_size
                    copied = True
                except Exception as e:
                    last_error = e

        if not copied:
            if isinstance(last_error, PermissionError):
                log.warning(
                    f"[!] Falha ao copiar {abs_path} (3 tentativas + autorreparo): acesso negado. "
                    f"Provavelmente algum programa está com esse arquivo aberto "
                    f"(FIFA Mod Manager, Live Editor Launcher, um editor de texto, etc.) — feche-os e rode de novo."
                )
            else:
                log.warning(f"[!] Falha ao copiar {abs_path} (3 tentativas): {last_error}")
            failed.append(key)

        # Heartbeat: a cada 20 arquivos OU a cada 3s, o que vier primeiro,
        # pra nunca ficar mais que alguns segundos em silêncio.
        if i % 20 == 0 or (time.time() - last_report) > 3:
            log.info(f"    ... {i}/{total} arquivos processados ({total_bytes / (1024*1024):.0f} MB copiados)")
            last_report = time.time()

    state = {
        "latest_snapshot_path": str(snapshot_dir),
        "buildid": get_installed_buildid(),
        "manifest": manifest,
        "updated_at": timestamp,
        "size_bytes": total_bytes,
    }
    capture_known_good_applied_mods(state)
    save_state(state)
    log.info(f"[+] Snapshot salvo em: {snapshot_dir} ({total_bytes / (1024**3):.1f} GB, {len(manifest)}/{total} arquivos)")

    if failed:
        log.warning(f"[!] {len(failed)} arquivo(s) NÃO entraram neste snapshot (ver avisos acima). Eles ficam")
        log.warning("    SEM proteção até o próximo backup bem-sucedido:")
        for key in failed:
            log.warning(f"    - {key}")

    # Se o antigo sobreviveu até aqui (disco diferente), agora sim pode sair.
    if old_snapshot and old_snapshot.exists():
        log.info(f"[*] Removendo snapshot anterior (agora substituído): {old_snapshot}")
        shutil.rmtree(old_snapshot, ignore_errors=True)

    cleanup_old_snapshots(keep_path=snapshot_dir)
    return True


# ======================================================================
# VERIFICAÇÃO DE INTEGRIDADE + RESTAURAÇÃO
# ======================================================================


def _key_to_real_path(key: str) -> Path:
    """Converte uma chave 'label/caminho/relativo' de volta pro caminho real no disco."""
    label, rel = key.split("/", 1)
    base, _recursive = TRACK_BASES[label]
    return base / rel


def verify_integrity(state: dict) -> list[str]:
    """Compara os arquivos atuais com o manifesto salvo. Retorna a lista de
    chaves (label/caminho) que estão diferentes ou sumiram."""
    manifest = state.get("manifest", {})
    broken = []
    for key, expected_hash in manifest.items():
        real_path = _key_to_real_path(key)
        if not real_path.exists():
            broken.append(key)
            continue
        try:
            if hash_file(real_path) != expected_hash:
                broken.append(key)
        except Exception:
            broken.append(key)
    return broken


def restore_broken_files(broken: list[str]) -> list[str]:
    """Tenta restaurar cada arquivo quebrado a partir do último snapshot bom.
    Retorna a lista de chaves que NÃO foi possível restaurar."""
    snapshot_dir = latest_snapshot_dir()
    failed = []
    if not snapshot_dir:
        log.warning("[!] Não há snapshot salvo ainda — nada pra restaurar.")
        return broken

    for key in broken:
        label, rel = key.split("/", 1)
        src = snapshot_dir / label / rel
        dest = _key_to_real_path(key)
        if not src.exists():
            log.warning(f"[!] {key} também não existe no snapshot — não dá pra restaurar.")
            failed.append(key)
            continue
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            log.info(f"[+] Restaurado: {key}")
        except Exception as e:
            log.warning(f"[!] Falha ao restaurar {key}: {e}")
            failed.append(key)
    return failed


# ======================================================================
# SANIDADE DO MOD MANAGER (config + mods aplicados)
# ======================================================================




def _read_mod_manager_json_with_retry() -> dict | None:
    last_error = None
    for attempt in range(3):
        try:
            return json.loads(FIFA_MOD_MANAGER_JSON.read_text(encoding="utf-8"))
        except Exception as e:
            last_error = e
            if attempt < 2:
                time.sleep(0.7)

    if isinstance(last_error, PermissionError):
        log.warning(f"[!] Não consegui ler {FIFA_MOD_MANAGER_JSON.name} — acesso negado (3 tentativas).")
        if attempt_permission_repair(FIFA_MOD_MANAGER_JSON):
            try:
                return json.loads(FIFA_MOD_MANAGER_JSON.read_text(encoding="utf-8"))
            except Exception as e:
                log.warning(f"[!] Ainda falhou depois do autorreparo: {e}")
        log.warning("    Feche programas que possam ter esse arquivo aberto e rode de novo.")
    else:
        log.warning(f"[!] Não consegui ler {FIFA_MOD_MANAGER_JSON.name} (3 tentativas): {last_error}")
    return None


def _find_active_profile(data: dict) -> tuple[str, dict] | None:
    try:
        profile_name = data["LastUsedProfileName"][MOD_MANAGER_GAME_KEY]
        profiles = data["Profiles"][MOD_MANAGER_GAME_KEY]
        profile = next(p for p in profiles if p.get("Name") == profile_name)
        return profile_name, profile
    except Exception as e:
        log.debug(f"Não consegui localizar o perfil ativo em {FIFA_MOD_MANAGER_JSON.name}: {e}")
        return None


def capture_known_good_applied_mods(state: dict):
    """Chamado depois de uma sessão confirmada como boa: se o perfil ativo
    tem mods aplicados agora, guarda essa lista exata no state, pra poder
    restaurar automaticamente se ela zerar de novo."""
    data = _read_mod_manager_json_with_retry()
    if data is None:
        return

    found = _find_active_profile(data)
    if not found:
        return
    profile_name, profile = found
    applied = profile.get("AppliedMods", [])

    if applied:
        state["known_good_applied_mods"] = applied
        state["known_good_profile_name"] = profile_name
        log.info(f"[*] Lista de mods aplicados guardada como referência ({len(applied)} mod(s), perfil '{profile_name}').")


def ensure_mod_manager_config() -> bool:
    """Uma única leitura/escrita do FIFA Mod Manager.json que resolve as duas
    coisas de uma vez: esvazia o UpdateCheckUri (evita o mod manager tentar
    falar com a plataforma de update dele) e garante que AppliedMods não
    fique vazio (restaura da lista boa conhecida, ou do padrão do script).
    Fundir os dois numa leitura/escrita só reduz o tempo que o arquivo fica
    aberto por nós — menos chance de brigar com outro programa mexendo nele
    ao mesmo tempo."""
    if not FIFA_MOD_MANAGER_JSON.exists():
        log.debug(f"{FIFA_MOD_MANAGER_JSON} não encontrado — pulando checagem de config.")
        return True

    # Re-checa AQUI, bem em cima da hora de ler/escrever — pode ter passado
    # bastante tempo (restauração de dezenas de arquivos) desde a checagem
    # lá no início do pré-voo, tempo suficiente pra você ter reaberto algo.
    check_locking_processes()

    data = _read_mod_manager_json_with_retry()
    if data is None:
        log.warning("    Não deu pra checar/corrigir o FIFA Mod Manager.json — siga com cautela.")
        return True

    changed = False

    # --- Parte 1: UpdateCheckUri ---
    update_cfg = data.get("UpdateConfig")
    if update_cfg and update_cfg.get("UpdateCheckUri"):
        update_cfg["UpdateCheckUri"] = ""
        changed = True
        log.info("[*] UpdateCheckUri será esvaziado.")

    # --- Parte 2: AppliedMods ---
    found = _find_active_profile(data)
    known_good_used = None
    if found:
        profile_name, profile = found
        applied = profile.get("AppliedMods", [])
        if applied:
            log.info(f"[+] Perfil '{profile_name}': {len(applied)} mod(s) aplicado(s).")
        else:
            state = load_valid_state()
            known_good = state.get("known_good_applied_mods")
            known_profile = state.get("known_good_profile_name")
            source = "última sessão confirmada como boa"

            if not known_good or known_profile != profile_name:
                known_good = DEFAULT_APPLIED_MODS
                source = "lista padrão configurada no script (ainda não há nenhuma sessão real capturada)"

            log.warning(f"[!] Perfil '{profile_name}' está com 'AppliedMods' VAZIO — restaurando automaticamente")
            log.warning(f"    {len(known_good)} mod(s) da {source}.")
            profile["AppliedMods"] = known_good
            known_good_used = known_good
            changed = True

    if not changed:
        return True

    try:
        atomic_write_json(FIFA_MOD_MANAGER_JSON, data)
    except Exception as e:
        log.warning(f"[!] Não consegui gravar {FIFA_MOD_MANAGER_JSON.name}: {e}")
        if known_good_used:
            resposta = input("    Continuar mesmo assim, sem mod nenhum? (s/n): ").strip().lower()
            return resposta == "s"
        return True

    if known_good_used is None:
        log.info("[+] FIFA Mod Manager.json atualizado (UpdateCheckUri).")
        return True

    # Confirma de verdade, relendo do disco — não assume que a escrita colou.
    verify_data = _read_mod_manager_json_with_retry()
    verify_found = _find_active_profile(verify_data) if verify_data else None
    verify_applied = verify_found[1].get("AppliedMods", []) if verify_found else []

    if verify_applied and len(verify_applied) == len(known_good_used):
        log.info(f"[+] Confirmado: AppliedMods agora tem {len(verify_applied)} mod(s) gravado(s) no disco.")
        return True

    log.warning("[!] Escrevi o AppliedMods, mas ao reler do disco ele NÃO bate com o esperado —")
    log.warning("    algo pode ter sobrescrito de novo logo em seguida (ex.: o Mod Manager reaberto).")
    resposta = input("    Continuar mesmo assim? (s/n): ").strip().lower()
    return resposta == "s"


def check_security_posture():
    """Checagem SOMENTE LEITURA do estado do Defender e das regras de
    firewall que você configurou manualmente. Não muda nada — só reporta,
    pra você notar se algo voltou ao padrão (ex.: update do Windows
    reativando o Defender)."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-MpComputerStatus | Select-Object RealTimeProtectionEnabled | ConvertTo-Json"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            status = json.loads(result.stdout)
            rtp = status.get("RealTimeProtectionEnabled")
            log.info(f"[*] Defender - Proteção em tempo real: {'LIGADA' if rtp else 'desligada'}")
        else:
            log.debug(f"Não consegui consultar o Defender: {result.stderr.strip()}")
    except Exception as e:
        log.debug(f"Checagem do Defender indisponível: {e}")

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetFirewallRule -DisplayName '*FCM*' | "
             "Select-Object DisplayName,Enabled | ConvertTo-Json"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            rules = json.loads(result.stdout)
            if isinstance(rules, dict):
                rules = [rules]
            if rules:
                for rule in rules:
                    estado = "ativa" if rule.get("Enabled") else "DESATIVADA"
                    log.info(f"[*] Firewall - '{rule.get('DisplayName')}': {estado}")
            else:
                log.warning("[!] Nenhuma regra de firewall '*FCM*' encontrada.")
        else:
            log.debug(f"Não consegui consultar o firewall: {result.stderr.strip()}")
    except Exception as e:
        log.debug(f"Checagem do firewall indisponível: {e}")


# Processos que, se abertos, mantêm arquivos de config travados (evita que o
# snapshot falhe silenciosamente em copiar/ler esses arquivos).
# Esses processos SÃO as ferramentas do mod — se estão de pé, sabemos com
# certeza que podem ter os arquivos de config abertos. Vale bloquear de verdade.
HARD_BLOCK_PROCESSES = [
    "FIFA Mod Manager.exe", "FCM Mod Launcher.exe", "Launcher.exe",
    "notepad.exe", "notepad++.exe",
]

# Editores genéricos que NÃO viraram bloqueio de verdade (menos usados nesse
# fluxo específico até agora). notepad/notepad++ subiram pra HARD_BLOCK
# porque, na prática, são o que você usa pra inspecionar esses arquivos.
SOFT_WARN_PROCESSES = ["Code.exe", "sublime_text.exe", "WINWORD.EXE"]


def _list_processes(names: list[str]) -> list[str]:
    names_lower = {n.lower() for n in names}
    running = []
    for proc in psutil.process_iter(["name"]):
        name = proc.info.get("name") or ""
        if name.lower() in names_lower:
            running.append(name)
    return sorted(set(running))


def check_locking_processes():
    """FIFA Mod Manager / FCM Mod Launcher / Live Editor Launcher: se estão
    de pé, sabemos com certeza que podem ter os arquivos de config abertos —
    PARA de verdade e espera confirmação. Editores genéricos (Notepad++,
    VS Code etc.): só avisa, sem bloquear — rodar não prova que têm o
    arquivo do mod aberto especificamente (podem estar abertos por
    qualquer outro motivo, como olhando o próprio log deste script)."""
    running_hard = _list_processes(HARD_BLOCK_PROCESSES)
    while running_hard:
        log.warning(f"[!] Programa(s) do mod aberto(s): {', '.join(running_hard)} — isso trava os arquivos de config.")
        input(f"    Feche {', '.join(running_hard)} e pressione Enter pra conferir de novo (ou Ctrl+C pra cancelar)... ")
        running_hard = _list_processes(HARD_BLOCK_PROCESSES)

    running_soft = _list_processes(SOFT_WARN_PROCESSES)
    if running_soft:
        log.warning(f"[!] Editor(es) de texto aberto(s): {', '.join(running_soft)}. Se ele tiver algum .json do")
        log.warning("    mod aberto especificamente, pode causar falha de leitura/cópia mais adiante no log.")


# ======================================================================
# PRÉ-VOO / LANÇAMENTO / PÓS-VOO
# ======================================================================


def pre_flight_check() -> bool:
    """Retorna True se está seguro seguir para o launcher."""
    log.info("=== PRÉ-VOO: verificando integridade da instalação ===")

    if not ensure_permissions():
        log.error("[XXXX] Não vou seguir sem confirmar as permissões — abortando.")
        return False

    check_security_posture()
    check_locking_processes()

    state = load_valid_state()

    if not state:
        log.info("[*] Nenhum snapshot anterior encontrado. Este será o snapshot inicial.")
        backup_snapshot()
        if not ensure_mod_manager_config():
            return False
        return True

    current_buildid = get_installed_buildid()
    stored_buildid = state.get("buildid", "")
    buildid_changed = bool(current_buildid and stored_buildid and current_buildid != stored_buildid)
    if buildid_changed:
        log.warning(
            f"[!] O buildid do jogo mudou (Steam atualizou): "
            f"{stored_buildid} -> {current_buildid}"
        )
        log.warning("[!] Verificando se algum arquivo do mod foi afetado...")

    broken = verify_integrity(state)
    if not broken:
        log.info("[+] Integridade OK. Nenhum arquivo rastreado foi alterado.")
        if buildid_changed:
            log.info("[*] Nada rastreado foi afetado pela atualização — só atualizando o buildid salvo.")
            state["buildid"] = current_buildid
            save_state(state)
        if not ensure_mod_manager_config():
            return False
        return True

    log.warning(f"[!] {len(broken)} arquivo(s) divergente(s) detectado(s):")
    for rel in broken:
        log.info(f"    - {rel}")

    failed = restore_broken_files(broken)
    if failed:
        log.error("\n[XXXX] NÃO SEGURO PARA JOGAR — os seguintes arquivos não puderam")
        log.info("        ser restaurados automaticamente. Resolva manualmente antes")
        log.info("        de abrir o launcher, ou risco real de crash:")
        for rel in failed:
            log.info(f"    - {rel}")
        return False

    log.info("[+] Todos os arquivos divergentes foram restaurados a partir do último snapshot bom.")
    if not ensure_mod_manager_config():
        return False
    return True


def launch_game():
    log.info("=== Abrindo o FCM Mod Launcher ===")
    if not MOD_LAUNCHER_EXE.exists():
        log.warning(f"[!] Não encontrei {MOD_LAUNCHER_EXE}")
        return
    try:
        # os.startfile usa ShellExecute por baixo, que sabe negociar um .exe
        # com manifesto "requireAdministrator" embutido — subprocess.Popen
        # (CreateProcess puro) não sabe, e falha com WinError 740 mesmo com
        # o nosso processo já rodando como Admin.
        os.startfile(str(MOD_LAUNCHER_EXE), cwd=str(MOD_LAUNCHER_EXE.parent))
    except Exception as e:
        log.error(f"[XXXX] Não consegui abrir {MOD_LAUNCHER_EXE.name}: {e}")
        return
    log.info("[*] Siga o fluxo manual normal (Configurar e Jogar -> Launch -> Continuar na Steam).")


def monitor_game_process(timeout_wait_start_seconds: int = 300):
    """Espera o FC26.exe aparecer (com um teto de espera, caso você cancele
    no meio do caminho) e depois espera ele fechar."""
    log.info(f"[*] Aguardando {GAME_EXE_NAME} iniciar (até {timeout_wait_start_seconds}s)...")
    waited = 0
    game_running = False

    while True:
        process_found = any(
            proc.info["name"] and proc.info["name"].lower() == GAME_EXE_NAME.lower()
            for proc in psutil.process_iter(["name"])
        )

        if process_found and not game_running:
            log.info(f"[+] {GAME_EXE_NAME} em execução.")
            game_running = True
        elif not process_found and game_running:
            log.info(f"[-] {GAME_EXE_NAME} foi encerrado.")
            return True
        elif not process_found and not game_running:
            waited += 3
            if waited >= timeout_wait_start_seconds:
                log.warning("[!] O jogo não chegou a abrir dentro do tempo esperado. Cancelando monitoramento.")
                return False

        time.sleep(3)


def post_flight():
    resposta = input("\nA sessão rodou bem, sem crash? (s/n): ").strip().lower()
    if resposta != "s":
        log.info("[*] Snapshot NÃO atualizado — mantendo o último estado saudável como rede de segurança.")
        log.info("    Se algo parece quebrado, rode o script de novo: ele vai restaurar sozinho.")
        return

    if not ensure_permissions():
        log.error("[XXXX] Permissões não confirmadas — snapshot NÃO será criado. O último estado")
        log.error("        saudável continua valendo como rede de segurança.")
        return

    state = load_valid_state()
    if state:
        changed = verify_integrity(state)
        buildid_same = get_installed_buildid() == state.get("buildid", "")
        if not changed and buildid_same:
            log.info("[*] Nada mudou desde o último snapshot — pulando criação de um novo (evita cópia redundante).")
            capture_known_good_applied_mods(state)
            save_state(state)
            return

    log.info("[*] Atualizando snapshot 'bom conhecido' com o estado atual...")
    backup_snapshot()


def backup_only():
    """Modo --somente-backup: cria um snapshot do estado ATUAL e sai, sem abrir
    o launcher nem o jogo. Útil antes de qualquer operação arriscada (ex.:
    desinstalar o patch do mod) — não depende de fechar o terminal na hora
    certa, como acontecia usando o pré-voo do fluxo normal."""
    log.info("=== MODO SOMENTE-BACKUP (jogo não será aberto) ===\n")

    if not ensure_permissions():
        log.error("[XXXX] Permissões não confirmadas — abortando antes de tentar qualquer backup.")
        return

    check_locking_processes()
    state = load_valid_state()

    if state:
        changed = verify_integrity(state)
        if changed:
            log.info(f"[*] {len(changed)} arquivo(s) diferente(s) do último snapshot salvo")
            log.info("    (isso é só informativo — neste modo não restauramos nada, só")
            log.info("    registramos o estado atual como o novo snapshot):")
            for key in changed:
                log.info(f"    - {key}")
        else:
            log.info("[*] Nada mudou desde o último snapshot.")
    else:
        log.info("[*] Nenhum snapshot anterior encontrado — este será o primeiro.")

    ok = backup_snapshot()
    if ok:
        log.info("\n[+] Backup concluído. O jogo NÃO foi aberto — pode prosseguir com segurança.")
    else:
        log.warning("\n[!] Backup NÃO foi criado (cancelado ou sem espaço). Veja os avisos acima.")


# ======================================================================
# MAIN
# ======================================================================


def parse_args():
    parser = argparse.ArgumentParser(
        description="Launcher de proteção para FC 26 + FCM 26."
    )
    parser.add_argument(
        "--somente-backup",
        action="store_true",
        help="Cria um snapshot do estado atual e sai, sem abrir o launcher/jogo.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    setup_logging()
    initialize_app_id()

    log.info("=== FC 26 + FCM 26 — LAUNCHER DE PROTEÇÃO ===\n")
    check_internet_connection()

    if args.somente_backup:
        backup_only()
        return

    if not pre_flight_check():
        log.error("\n[X] Abortando — resolva os arquivos listados acima antes de tentar de novo.")
        sys.exit(1)

    launch_game()
    started = monitor_game_process()
    if started:
        post_flight()

    log.info("\n=== PROCESSO CONCLUÍDO ===")


if __name__ == "__main__":
    main()