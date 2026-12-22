#!/bin/sh
# Prova installazione, test e rimozione in un container pulito.
set -eu
if command -v pacman >/dev/null; then pacman -Sy --noconfirm >/dev/null; fi
VPN_UNIPI_SRC=/src sh /src/install.sh
command -v secret-tool
python3 /src/tests/test_app.py
sh /src/install.sh --uninstall
test ! -e "$HOME/.local/bin/vpn-unipi-gui.py"
echo CONTAINER OK
