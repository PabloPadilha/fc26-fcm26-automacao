"""
FC26_Launcher_GUI.py
Interface gráfica — porta de entrada pros três scripts de automação do FC 26.

Não reimplementa a lógica de nada: cada botão abre o script certo numa janela
de console de verdade, onde todas as perguntas interativas (confirmar sessão,
fechar programas travando, etc.) continuam funcionando exatamente como já
funcionam. A interface só cuida de: escolher a ação e, pra backup e
restauração, pedir confirmação em dois passos antes de disparar o script.

Precisa estar na MESMA PASTA que Inicia_FC26.py e Restaura_Instalacao_FC26.py.
"""

import ctypes
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox

if getattr(sys, "frozen", False):
    # Empacotado pelo PyInstaller: __file__ aponta pra pasta temporária de
    # extração (_MEIxxxxx), não pra onde o .exe realmente está. sys.executable
    # é o caminho real do .exe nesse caso.
    SCRIPT_DIR = Path(sys.executable).resolve().parent
else:
    SCRIPT_DIR = Path(__file__).resolve().parent
INICIA_SCRIPT = SCRIPT_DIR / "Inicia_FC26.py"
RESTAURA_SCRIPT = SCRIPT_DIR / "Restaura_Instalacao_FC26.py"

BG = "#12131a"
PANEL = "#1c1e29"
ACCENT = "#4f8cff"
ACCENT_DANGER = "#ff5c5c"
TEXT = "#e8e9ee"
SUBTEXT = "#8b8d9b"


def launch_in_console(script_path: Path, args=None, minimized: bool = True):
    """Abre o script numa janela de console nova, separada, que fica aberta
    depois (pra você ver o resultado e responder às perguntas interativas).
    'quiet': abre minimizada por padrão e limpa o banner padrão do cmd
    (versão do Windows, copyright) logo de cara, pra não poluir a tela."""
    args = args or []
    if not script_path.exists():
        messagebox.showerror("Arquivo não encontrado", f"Não achei:\n{script_path}")
        return

    cmd_parts = ["python", f'"{script_path}"'] + args
    cmd_line = " ".join(cmd_parts)
    min_flag = "/min " if minimized else ""
    # cls logo no início apaga o banner "Microsoft Windows [versão...]" que
    # o cmd sempre mostra ao abrir. /k mantém a janela aberta depois do
    # script terminar, pra você ver o resultado final.
    subprocess.Popen(
        f'start "FC26 Automação" {min_flag}cmd /k "cls && {cmd_line}"',
        shell=True, cwd=str(SCRIPT_DIR),
    )


def confirm_twice(title: str, msg1: str, msg2: str, danger: bool = False) -> bool:
    icon = "warning" if danger else "question"
    if not messagebox.askyesno(title, msg1, icon=icon):
        return False
    return messagebox.askyesno(title, msg2, icon=icon)


def acao_iniciar_jogo():
    launch_in_console(INICIA_SCRIPT)


def acao_backup():
    ok = confirm_twice(
        "Criar backup",
        "Isso vai rodar a verificação de permissões e criar um snapshot do estado atual.\n\n"
        "Pode levar vários minutos. Continuar?",
        "Confirma mesmo? Isso vai substituir o snapshot anterior salvo.",
    )
    if ok:
        launch_in_console(INICIA_SCRIPT, args=["--somente-backup"])


def acao_restaurar():
    ok = confirm_twice(
        "Restaurar instalação",
        "Isso vai SOBRESCREVER os arquivos atuais do jogo/mod com um snapshot salvo.\n\n"
        "Use só se algo estiver quebrado. Continuar?",
        "Tem certeza ABSOLUTA? Essa ação não pode ser desfeita.",
        danger=True,
    )
    if ok:
        launch_in_console(RESTAURA_SCRIPT)


def build_button(parent, text, subtitle, color, command, title_font="Segoe UI", desc_font="Segoe UI"):
    frame = tk.Frame(parent, bg=PANEL, cursor="hand2", highlightthickness=1,
                      highlightbackground="#2a2c3a", highlightcolor="#2a2c3a")
    frame.pack(fill="x", padx=28, pady=10, ipady=14)

    title_lbl = tk.Label(frame, text=text, font=(title_font, 15, "bold"),
                          fg=TEXT, bg=PANEL, anchor="w")
    title_lbl.pack(fill="x", padx=18, pady=(6, 0))

    sub_lbl = tk.Label(frame, text=subtitle, font=(desc_font, 9),
                        fg=SUBTEXT, bg=PANEL, anchor="w", justify="left", wraplength=420)
    sub_lbl.pack(fill="x", padx=18, pady=(2, 6))


    bar = tk.Frame(frame, bg=color, height=3)
    bar.pack(fill="x", padx=18)

    for widget in (frame, title_lbl, sub_lbl):
        widget.bind("<Button-1>", lambda e: command())

    def on_enter(e):
        frame.configure(highlightbackground=color, highlightcolor=color)

    def on_leave(e):
        frame.configure(highlightbackground="#2a2c3a", highlightcolor="#2a2c3a")

    for widget in (frame, title_lbl, sub_lbl):
        widget.bind("<Enter>", on_enter)
        widget.bind("<Leave>", on_leave)

    return frame


def load_local_ttf(ttf_path: Path) -> bool:
    """Registra um .ttf LOCAL como fonte disponível pro processo atual (só
    enquanto o programa está aberto — não instala nada no Windows). Genérico:
    funciona com qualquer arquivo .ttf que você aponte, não é específico de
    nenhuma fonte em particular. Retorna True se conseguiu carregar."""
    if not ttf_path.exists():
        return False
    try:
        # FR_PRIVATE (0x10): só este processo enxerga a fonte carregada.
        added = ctypes.windll.gdi32.AddFontResourceExW(str(ttf_path), 0x10, 0)
        return added > 0
    except Exception:
        return False


def resolve_ui_fonts(font_map: dict, fallback: str) -> dict:
    """font_map: {papel: (caminho_ttf_ou_None, nome_da_família)}.
    Carrega cada .ttf listado e devolve {papel: nome_a_usar} — usando o nome
    real se carregou, ou o fallback se o arquivo não existir/falhar. Assim
    cada Label/botão pode ter seu próprio peso sem repetir a lógica de carga."""
    resolved = {}
    for role, (path, family_name) in font_map.items():
        if path and load_local_ttf(path):
            resolved[role] = family_name
        else:
            resolved[role] = fallback
    return resolved


def main():
    root = tk.Tk()

    # Preencha os caminhos e o nome interno de cada peso que quiser usar.
    # Deixe o caminho como None (ou apague a linha) pra esse papel cair no
    # fallback "Segoe UI" sem erro. O nome da família é o que está embutido
    # no próprio arquivo (geralmente aparece ao abrir o .ttf no Explorer).
    FONTS_DIR = SCRIPT_DIR / "fonts"  # ajuste se a pasta for outra
    font_map = {
        "titulo":       (FONTS_DIR / "CruyffSansExpanded-Heavy.ttf", "Cruyff Sans Expanded Heavy"),
        "subtitulo":    (FONTS_DIR / "CruyffSans-Light.ttf",         "Cruyff Sans Light"),
        "botao_titulo": (FONTS_DIR / "CruyffSans-Medium.ttf",        "Cruyff Sans Medium"),
        "botao_desc":   (FONTS_DIR / "CruyffSansCondensed-Regular.ttf", "Cruyff Sans Condensed"),
        "rodape":       (FONTS_DIR / "CruyffSansMono-Regular.ttf",   "Cruyff Sans Mono"),
    }
    fonts = resolve_ui_fonts(font_map, fallback="Segoe UI")

    root.title("FC26 - Automação apenas")
    root.configure(bg=BG)
    root.geometry("480x480")
    root.resizable(True, True)

    header = tk.Frame(root, bg=BG)
    header.pack(fill="x", pady=(28, 6))
    tk.Label(header, text="FC 26 + FCM 26", font=(fonts["titulo"], 20, "bold"),
              fg=TEXT, bg=BG).pack()
    tk.Label(header, text="Automação e proteção do mod", font=(fonts["subtitulo"], 10),
              fg=SUBTEXT, bg=BG).pack(pady=(2, 0))

    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True, pady=10)

    build_button(
        body, "▶  Iniciar o jogo",
        "Verifica integridade, garante os mods aplicados e abre o launcher.",
        ACCENT, acao_iniciar_jogo, title_font=fonts["botao_titulo"], desc_font=fonts["botao_desc"],
    )
    build_button(
        body, "💾  Fazer backup",
        "Cria um snapshot do estado atual, sem abrir o jogo. Pede confirmação dupla.",
        ACCENT, acao_backup, title_font=fonts["botao_titulo"], desc_font=fonts["botao_desc"],
    )
    build_button(
        body, "⟲  Restaurar instalação",
        "Sobrescreve os arquivos atuais com um snapshot salvo. Use só se algo quebrou. Pede confirmação dupla.",
        ACCENT_DANGER, acao_restaurar, title_font=fonts["botao_titulo"], desc_font=fonts["botao_desc"],
    )

    footer = tk.Label(root, text=f"Pasta: {SCRIPT_DIR}", font=(fonts["rodape"], 8),
                       fg=SUBTEXT, bg=BG)
    footer.pack(side="bottom", pady=10)

    root.mainloop()


if __name__ == "__main__":
    main()