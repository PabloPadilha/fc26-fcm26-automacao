"""
Restaura_Instalacao_FC26.py
Restauração forçada e completa do FC 26 + FCM 26 a partir de um snapshot salvo
pelo Inicia_FC26.py.

Isto NÃO substitui uma instalação do zero (que exige baixar arquivos no site
oficial com login, digitar a serial no instalador e reordenar os mods na
interface do Mod Manager — passos manuais/gráficos que não dá pra automatizar
com segurança). O que este script faz é diferente e, na prática, cobre a
maior parte dos casos reais: pega um snapshot que você sabe que funcionava e
sobrescreve TUDO que está rastreado com aquele estado, sem precisar da serial
de novo.

Use quando: o jogo não abre mais, crasha, ou você suspeita que a Steam
sobrescreveu algo do mod e quer voltar pro último (ou outro) estado bom.
"""

import sys
from pathlib import Path

# Reaproveita toda a configuração e as funções de baixo nível do launcher
# principal (precisa estar na mesma pasta).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import Inicia_FC26 as core  # noqa: E402


def list_snapshots() -> list[Path]:
    found = []
    for root in core.all_backup_roots():
        if not root.exists():
            continue
        found.extend(
            p for p in root.iterdir() if p.is_dir() and p.name.startswith("snapshot_")
        )
    return sorted(found, reverse=True)


def choose_snapshot() -> Path | None:
    snapshots = list_snapshots()
    if not snapshots:
        print("[!] Nenhum snapshot encontrado em nenhum dos discos configurados:")
        for root in core.all_backup_roots():
            print(f"    - {root}")
        print("    Rode o Inicia_FC26.py pelo menos uma vez antes de usar este script.")
        return None

    print("Snapshots disponíveis (mais recente primeiro):")
    for i, snap in enumerate(snapshots):
        marker = " (mais recente)" if i == 0 else ""
        print(f"  [{i}] {snap}{marker}")

    escolha = input(f"\nQual usar? (Enter = mais recente, ou número): ").strip()
    if escolha == "":
        return snapshots[0]
    try:
        idx = int(escolha)
        return snapshots[idx]
    except (ValueError, IndexError):
        print("[!] Escolha inválida.")
        return None


def force_restore(snapshot_dir: Path):
    print(f"\n[*] Restaurando TUDO a partir de: {snapshot_dir.name}")
    restored = 0
    failed = []

    for label, (base, _recursive) in core.TRACK_BASES.items():
        snap_label_dir = snapshot_dir / label
        if not snap_label_dir.exists():
            continue
        for src in snap_label_dir.rglob("*"):
            if not src.is_file():
                continue
            rel = src.relative_to(snap_label_dir)
            dest = base / rel
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                import shutil
                shutil.copy2(src, dest)
                restored += 1
            except Exception as e:
                failed.append((str(dest), str(e)))

    print(f"[+] {restored} arquivo(s) restaurado(s).")
    if failed:
        print(f"[!] {len(failed)} arquivo(s) falharam:")
        for path, err in failed:
            print(f"    - {path}: {err}")
    else:
        print("[+] Restauração completa sem erros.")

    print("\nPróximo passo: abra o 'FCM Mod Launcher.exe' normalmente.")


def main():
    print("=== RESTAURAÇÃO COMPLETA — FC 26 + FCM 26 ===\n")
    snapshot_dir = choose_snapshot()
    if not snapshot_dir:
        sys.exit(1)

    confirm = input(
        f"\nIsso vai SOBRESCREVER os arquivos atuais do jogo/mod com o "
        f"snapshot '{snapshot_dir.name}'. Confirma? (s/n): "
    ).strip().lower()
    if confirm != "s":
        print("Cancelado.")
        sys.exit(0)

    force_restore(snapshot_dir)


if __name__ == "__main__":
    main()