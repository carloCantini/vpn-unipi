#!/bin/sh
# Installa (o aggiorna) VPN UniPi per l'utente corrente. Rimozione: install.sh --uninstall
set -eu

REPO="carloCantini/vpn-unipi"
RAW="https://raw.githubusercontent.com/$REPO/main"
BIN="$HOME/.local/bin"
APP="$BIN/vpn-unipi-gui.py"
DESKTOP="${XDG_DATA_HOME:-$HOME/.local/share}/applications/vpn-unipi.desktop"

say() { printf '%s\n' "$*"; }
die() { printf 'Errore: %s\n' "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }

as_root() {
    if [ "$(id -u)" -eq 0 ]; then "$@"
    elif has sudo; then sudo "$@"
    else die "serve sudo per installare i pacchetti. Esegui come root: $*"
    fi
}

deps_ok() { qt_ok && has secret-tool; }

qt_ok() { has python3 && python3 -c 'import PyQt6.QtWidgets' >/dev/null 2>&1; }

install_deps() {
    say "Installo Python, PyQt6 e secret-tool con il gestore pacchetti (può chiedere la password)..."
    if has apt-get; then as_root apt-get update -q && as_root apt-get install -y python3 python3-pyqt6 libsecret-tools
    elif has dnf; then as_root dnf install -y python3 python3-pyqt6 libsecret
    elif has pacman; then as_root pacman -S --needed --noconfirm python python-pyqt6 libsecret
    elif has zypper; then as_root zypper --non-interactive install python3 python3-PyQt6 libsecret-tools
    else die "distribuzione non riconosciuta: installa Python 3 e PyQt6, poi rilancia."
    fi
    qt_ok || die "PyQt6 non funziona con il python3 di sistema: installalo a mano e rilancia."
}

main() {
    if [ "${1:-}" = "--uninstall" ]; then
        rm -f "$APP" "$DESKTOP"
        say "VPN UniPi rimossa. Per eliminare anche le credenziali:"
        say "  secret-tool clear application vpn-unipi; rm -r ~/.config/vpn-unipi"
        return
    fi

    deps_ok || install_deps

    mkdir -p "$BIN" "$(dirname "$DESKTOP")"
    tmp=$(mktemp "$BIN/.vpn-unipi.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    if [ -n "${VPN_UNIPI_SRC:-}" ]; then
        cp "$VPN_UNIPI_SRC/vpn-unipi-gui.py" "$tmp"
    elif has curl; then
        curl -fsSL "$RAW/vpn-unipi-gui.py" -o "$tmp"
    elif has wget; then
        wget -qO "$tmp" "$RAW/vpn-unipi-gui.py"
    else
        die "serve curl oppure wget."
    fi
    python3 "$tmp" --version || die "il file scaricato non funziona: installazione annullata."
    chmod 755 "$tmp"
    mv "$tmp" "$APP"

    cat > "$DESKTOP" <<EOF
[Desktop Entry]
Name=VPN UniPi
Comment=Icona e finestra per la VPN dell'Università di Pisa (non ufficiale)
Exec=python3 "$APP"
Icon=network-vpn
Terminal=false
Type=Application
Categories=Network;
EOF

    say "Fatto: apri \"VPN UniPi\" dal menu delle applicazioni."
    if ! has startct && [ ! -x /usr/local/Aventail/startct.sh ]; then
        say ""
        say "ATTENZIONE: manca il client SonicWall Connect Tunnel, necessario per collegarsi."
        say "Istruzioni: https://github.com/$REPO#requisiti"
    fi
}

main "$@"
