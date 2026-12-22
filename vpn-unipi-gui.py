#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""VPN UniPi: icona nel vassoio e finestra per SonicWall Connect Tunnel."""
import sys
import os
import re
import gc
import glob
import json
import time
import ctypes
import shutil
import signal
import socket
import subprocess
from collections import deque
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QTextEdit, QGroupBox, QCheckBox, QComboBox,
    QSystemTrayIcon, QMenu
)
from PyQt6.QtCore import QObject, QPointF, QProcess, QSocketNotifier, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

VERSION = "1.1.0"
CONFIG_DIR = os.path.expanduser("~/.config/vpn-unipi")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

INSTANCE_NAME = f"\0vpn-unipi-gui-{os.getuid()}"  # socket astratto: sparisce col processo
MAX_RETRIES = 1  # uno solo: con la password sbagliata si rischia il blocco dell'account
CLIENT_TMP = "/tmp/aventail-ct"  # unica cartella temporanea usata dal client
SECRET_ATTRS = ("application", "vpn-unipi")
LOG_LINES = 300
RTMGRP_LINK = 1  # gruppo netlink: interfacce di rete aggiunte/rimosse/modificate
CLIENT_FILES = {"SnwlConnect.jar", "startct", "startct.sh", "startctui", "startctui.sh"}
CLIENT_PATHS = ("/usr/bin/startct", "/usr/local/Aventail/startct.sh")

# stato -> (testo, colore)
STATES = {
    "connected": ("VPN CONNESSA", "#2e9e3f"),
    "connecting": ("CONNESSIONE IN CORSO...", "#1e88e5"),
    "disconnected": ("NON CONNESSO", "#f57c00"),
}

def compute_state(client_running, tunnel_up, retry_pending=False):
    if client_running and tunnel_up:
        return "connected"
    if client_running or retry_pending:
        return "connecting"
    return "disconnected"

def tunnel_up():
    return bool(glob.glob("/sys/class/net/tun*"))

def is_client(args):
    """Riconosce il client dalla riga di comando, senza confonderlo con altri programmi."""
    names = [os.path.basename(a) for a in args]
    if not names:
        return False
    if names[0] == "AvConnect" or names[0] in CLIENT_FILES:
        return True
    return names[0] in ("java", "bash", "sh") and any(n in CLIENT_FILES for n in names[1:])

def client_pids():
    """Cerca il client leggendo /proc, senza lanciare programmi esterni."""
    pids = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    args = f.read().decode("utf-8", "replace").split("\0")
            except OSError:
                continue
            if is_client(args):
                pids.append(int(pid))
    return pids

def client_running():
    return bool(client_pids())

def find_client():
    return shutil.which("startct") or next((p for p in CLIENT_PATHS if os.access(p, os.X_OK)), None)

def release_memory():
    """Restituisce al sistema la memoria liberata (es. dalla finestra chiusa)."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass

def is_username_prompt(text):
    """Il client si è fermato in attesa di un nome utente."""
    return re.search(r"user ?name[^\n]*:\s*$", text, re.IGNORECASE) is not None

def make_icon(color):
    """Scudo colorato, disegnato a più risoluzioni."""
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 32, size / 32)
        shield = QPainterPath()
        shield.moveTo(16, 2)
        shield.lineTo(28, 6)
        shield.lineTo(28, 15)
        shield.cubicTo(28, 23, 22, 28, 16, 30)
        shield.cubicTo(10, 28, 4, 23, 4, 15)
        shield.lineTo(4, 6)
        shield.closeSubpath()
        p.fillPath(shield, QColor(color))
        p.setPen(QPen(QColor("white"), 3.2, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([QPointF(10, 10), QPointF(16, 21), QPointF(22, 10)])
        p.end()
        icon.addPixmap(pix)
    return icon

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "server": "access.unipi.it",
        "realm": "Studenti",
        "group": "1",
        "user": ""
    }

def secret_tool(*args, stdin=None):
    """Esegue secret-tool (portachiavi di sistema). None se non è utilizzabile."""
    try:
        # Il tempo serve all'utente per sbloccare il portachiavi, se è chiuso
        return subprocess.run(["secret-tool", *args], input=stdin, capture_output=True,
                              encoding="utf-8", timeout=60)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None

def keyring_get():
    """La password salvata, "" se non c'è, None se il portachiavi non risponde."""
    r = secret_tool("lookup", *SECRET_ATTRS)
    if r is None or (r.returncode != 0 and r.stderr.strip()):
        return None
    return r.stdout if r.returncode == 0 else ""

def keyring_set(password):
    """Salva la password e la rilegge: True solo se è davvero nel portachiavi."""
    r = secret_tool("store", "--label=VPN UniPi", *SECRET_ATTRS, stdin=password)
    return r is not None and r.returncode == 0 and keyring_get() == password

def keyring_clear():
    secret_tool("clear", *SECRET_ATTRS)

def save_config(data):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        # Senza portachiavi contiene la password: mai leggibile da altri, nemmeno per un istante
        fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Errore salvataggio: {e}")

class VPNWindow(QMainWindow):
    """Finestra: esiste solo mentre è aperta."""

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("VPN UniPi - Connect Tunnel")
        self.resize(540, 680)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        # Sezione configurazione
        cred_group = QGroupBox("Credenziali e Parametri")
        cred_layout = QVBoxLayout(cred_group)

        # Server
        cred_layout.addWidget(QLabel("Server VPN:"))
        self.server_input = QLineEdit(ctl.cfg.get("server", "access.unipi.it"))
        cred_layout.addWidget(self.server_input)

        # Realm
        cred_layout.addWidget(QLabel("Realm / Dominio:"))
        self.realm_input = QLineEdit(ctl.cfg.get("realm", "Studenti"))
        cred_layout.addWidget(self.realm_input)

        # Gruppo di Login (Menu a tendina)
        cred_layout.addWidget(QLabel("Modalità di Accesso (Login Group):"))
        self.group_combo = QComboBox()
        self.group_combo.addItem("1. Accesso Risorse UNIPI (Consigliato)", "1")
        self.group_combo.addItem("2. Internet attraverso UNIPI (Tutto il traffico)", "2")
        self.group_combo.addItem("3. Personale Esterno", "3")
        self.group_combo.addItem("4. Reti Dipartimentali", "4")
        
        # Ripristina selezione salvata
        saved_group = ctl.cfg.get("group", "1")
        index = self.group_combo.findData(saved_group)
        if index >= 0:
            self.group_combo.setCurrentIndex(index)
        cred_layout.addWidget(self.group_combo)

        # Nome Utente
        cred_layout.addWidget(QLabel("Nome Utente / Matricola:"))
        self.user_input = QLineEdit(ctl.cfg.get("user", ""))
        cred_layout.addWidget(self.user_input)

        # Password
        cred_layout.addWidget(QLabel("Password:"))
        self.saved_pass = ctl.get_password()
        self.pass_input = QLineEdit(self.saved_pass)
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        cred_layout.addWidget(self.pass_input)

        # Checkbox Mostra Password
        self.show_pass_cb = QCheckBox("Mostra password")
        self.show_pass_cb.toggled.connect(self.toggle_password)
        cred_layout.addWidget(self.show_pass_cb)

        main_layout.addWidget(cred_group)

        # Pulsanti Connetti / Disconnetti
        btn_layout = QHBoxLayout()
        self.btn_connect = QPushButton("▶ Connetti")
        self.btn_connect.setStyleSheet("background-color: #2e7d32; color: white; font-weight: bold; padding: 8px;")
        self.btn_connect.clicked.connect(self.on_connect)
        btn_layout.addWidget(self.btn_connect)

        self.btn_disconnect = QPushButton("⏹ Disconnetti")
        self.btn_disconnect.setStyleSheet("background-color: #c62828; color: white; font-weight: bold; padding: 8px;")
        self.btn_disconnect.clicked.connect(ctl.disconnect_vpn)
        btn_layout.addWidget(self.btn_disconnect)

        main_layout.addLayout(btn_layout)

        # Banner stato
        self.status_label = QLabel("Stato: Controllo in corso...")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont()
        font.setBold(True)
        self.status_label.setFont(font)
        self.status_label.setStyleSheet("padding: 6px; border-radius: 4px; background-color: #555; color: white;")
        main_layout.addWidget(self.status_label)

        # Registro log
        log_group = QGroupBox("Registro Attività")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("background-color: #1e1e1e; color: #dcdcdc; font-family: monospace;")
        log_layout.addWidget(self.log_view)

        btn_clear = QPushButton("Pulisci log")
        btn_clear.clicked.connect(self.clear_log)
        log_layout.addWidget(btn_clear)

        main_layout.addWidget(log_group)

    def toggle_password(self, checked):
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)

    def clear_log(self):
        self.ctl.log_lines.clear()
        self.log_view.clear()

    def store_fields(self):
        data = {
            "server": self.server_input.text().strip(),
            "realm": self.realm_input.text().strip(),
            "group": self.group_combo.currentData(),
            "user": self.user_input.text().strip()
        }
        self.ctl.update_config(data)
        # Solo se modificata: un portachiavi bloccato non deve cancellare la password
        password = self.pass_input.text()
        if password != self.saved_pass:
            self.ctl.set_password(password)
            self.saved_pass = password

    def on_connect(self):
        self.store_fields()
        self.ctl.connect_vpn()

    def show_state(self, state, icon):
        text, color = STATES[state]
        self.status_label.setText(f"Stato: {text}")
        self.status_label.setStyleSheet(f"padding: 6px; border-radius: 4px; background-color: {color}; color: white;")
        self.setWindowIcon(icon)
        self.btn_connect.setEnabled(state == "disconnected")
        self.btn_disconnect.setEnabled(state != "disconnected")

    def closeEvent(self, event):
        self.store_fields()
        self.ctl.window = None
        event.accept()
        if QSystemTrayIcon.isSystemTrayAvailable():
            QTimer.singleShot(500, release_memory)
        else:
            self.ctl.quit_app()


class VPNController(QObject):
    """Resta in background: icona nel vassoio, client VPN e stato.

    A riposo non c'è nessun timer: il kernel avvisa quando cambia
    un'interfaccia di rete e QProcess avvisa quando termina il client.
    """

    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.window = None
        self.process = None
        self.choice_sent = False
        self.state = None
        self.tun = False
        self.retries = 0
        self.log_lines = deque(maxlen=LOG_LINES)

        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.start_client)

        # Attivo solo in fase di connessione con un client non avviato da qui
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(3000)
        self.poll_timer.timeout.connect(self.check_connection_state)

        self.init_tray()

        self.netlink = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW | socket.SOCK_NONBLOCK, 0)
        self.netlink.bind((0, RTMGRP_LINK))
        self.net_notifier = QSocketNotifier(self.netlink.fileno(), QSocketNotifier.Type.Read, self)
        self.net_notifier.activated.connect(self.on_network_event)

        self.check_connection_state()
        QTimer.singleShot(0, self.migrate_password)

    def update_config(self, data):
        if "pass" in self.cfg:
            data = {**data, "pass": self.cfg["pass"]}
        if data != self.cfg:
            self.cfg = data
            save_config(data)

    def get_password(self):
        """Letta solo quando serve, così non resta in memoria."""
        if self.cfg.get("pass"):
            return self.cfg["pass"]
        password = keyring_get()
        if password is None:
            self.log("Portachiavi di sistema non disponibile o bloccato.")
        return password or ""

    def set_password(self, password):
        cfg = {k: val for k, val in self.cfg.items() if k != "pass"}
        if not password:
            keyring_clear()
        elif keyring_set(password):
            self.log("Password salvata nel portachiavi di sistema.")
        else:
            cfg["pass"] = password
            self.log("Portachiavi non disponibile: password salvata in chiaro nel file di configurazione.")
        if cfg != self.cfg:
            self.cfg = cfg
            save_config(cfg)

    def migrate_password(self):
        """Toglie dal file la password salvata dalle versioni precedenti."""
        if self.cfg.get("pass"):
            self.set_password(self.cfg["pass"])

    def init_tray(self):
        self.icons = {name: make_icon(color) for name, (_, color) in STATES.items()}
        self.tray = QSystemTrayIcon(self.icons["disconnected"], self)

        self.menu = menu = QMenu()
        self.act_status = menu.addAction("")
        self.act_status.setEnabled(False)
        menu.addSeparator()
        self.act_connect = menu.addAction("Connetti", self.connect_vpn)
        self.act_disconnect = menu.addAction("Disconnetti", self.disconnect_vpn)
        menu.addSeparator()
        menu.addAction("Apri finestra", self.show_window)
        menu.addAction("Disconnetti ed esci", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.window:
                self.window.close()
            else:
                self.show_window()

    def show_window(self):
        if not self.window:
            self.window = VPNWindow(self)
            for line in self.log_lines:
                self.window.log_view.append(line)
            self.window.show_state(self.state, self.icons[self.state])
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def quit_app(self):
        if self.state != "disconnected":
            self.disconnect_vpn()
        self.tray.hide()
        QApplication.quit()

    def notify_error(self, text):
        self.log(f"ERRORE: {text}")
        self.tray.showMessage("VPN UniPi", text, QSystemTrayIcon.MessageIcon.Warning)

    def log(self, text):
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        self.log_lines.append(line)
        if self.window:
            self.window.log_view.append(line)

    def cleanup_old_instances(self):
        """Termina i processi residui del client (e solo quelli)."""
        for pid in client_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError as e:
                self.log(f"Impossibile terminare il processo {pid}: {e.strerror}")
        shutil.rmtree(CLIENT_TMP, ignore_errors=True)

    def connect_vpn(self):
        self.retries = 0
        self.start_client()

    def start_client(self):
        self.retry_timer.stop()
        cfg = self.cfg
        password = self.get_password() if cfg.get("user") else ""
        if not password:
            self.log("ERRORE: Inserisci Nome Utente e Password.")
            self.show_window()
            return

        client = find_client()
        if not client:
            self.notify_error("SonicWall Connect Tunnel non è installato: vedi le istruzioni nel README.")
            self.show_window()
            return

        # Pulizia preliminare automatica di vecchi processi
        self.cleanup_old_instances()
        self.choice_sent = False

        self.log(f"Avvio connessione verso {cfg['server']} (Realm: {cfg['realm']}, User: {cfg['user']})...")

        self.drop_process()

        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.on_stdout)
        self.process.readyReadStandardError.connect(self.on_stderr)
        self.process.finished.connect(self.on_finished)

        args = [
            "-s", cfg["server"],
            "-u", cfg["user"],
            "-p", password,
            "-r", cfg["realm"]
        ]

        self.process.start(client, args)
        self.process.waitForStarted(2000)
        self.check_connection_state()

    def drop_process(self):
        """Abbandona il client precedente senza più ascoltarne l'output."""
        if self.process:
            self.process.disconnect()
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
                self.process.waitForFinished(2000)
            self.process.deleteLater()
            self.process = None

    def handle_username_prompt(self):
        """Il client a volte richiede l'username: resetta e riprova da solo."""
        self.drop_process()
        self.cleanup_old_instances()
        if self.retries < MAX_RETRIES:
            self.retries += 1
            self.log(">>> Il client ha richiesto l'username: reset e nuovo tentativo...")
            self.retry_timer.start(2000)
        else:
            self.notify_error("Connessione non riuscita: controlla nome utente e password.")
        self.check_connection_state()

    def on_stdout(self):
        data = self.process.readAllStandardOutput().data().decode("utf-8", errors="replace")
        for line in data.strip().splitlines():
            if line:
                self.log(f"[OUT] {line}")

        # Risposta automatica alla richiesta del gruppo di accesso
        if ("Enter your choice" in data or "Login Group:" in data) and not self.choice_sent:
            chosen = self.cfg.get("group", "1")
            self.log(f">>> Invio automatico scelta gruppo: {chosen}")
            self.process.write(f"{chosen}\n".encode("utf-8"))
            self.choice_sent = True

        # Risposta automatica a eventuali richieste di accettazione certificato
        if "(y/n)" in data.lower() and "certificate" in data.lower():
            self.log(">>> Accettazione automatica del certificato...")
            self.process.write(b"y\n")

        if is_username_prompt(data):
            self.handle_username_prompt()

    def on_stderr(self):
        data = self.process.readAllStandardError().data().decode("utf-8", errors="replace")
        for line in data.strip().splitlines():
            if line:
                self.log(f"[ERR] {line}")

    def on_finished(self, exit_code, exit_status):
        self.log(f"Procedura completata (Codice di uscita: {exit_code})")
        self.check_connection_state()

    def disconnect_vpn(self):
        self.log("Disconnessione in corso...")
        self.retry_timer.stop()
        self.drop_process()
        self.cleanup_old_instances()
        self.log("Disconnessione completata e processi liberati.")
        self.check_connection_state()

    def on_network_event(self):
        try:
            while self.netlink.recv(65536):
                pass
        except OSError:
            pass  # coda svuotata
        if tunnel_up() != self.tun:
            self.check_connection_state()

    def check_connection_state(self):
        # Il client da solo non basta: resta vivo anche mentre si riconnette.
        # La VPN è attiva solo quando esiste anche l'interfaccia tun.
        self.tun = tunnel_up()
        state = compute_state(client_running(), self.tun, self.retry_timer.isActive())

        own = self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning
        if state == "connecting" and not own and not self.retry_timer.isActive():
            if not self.poll_timer.isActive():
                self.poll_timer.start()
        else:
            self.poll_timer.stop()

        if state == self.state:
            return
        self.state = state
        if state == "connected":
            self.retries = 0

        text = STATES[state][0]
        self.tray.setIcon(self.icons[state])
        self.tray.setToolTip(f"VPN UniPi: {text.lower()}")
        self.act_status.setText(text)
        self.act_connect.setEnabled(state == "disconnected")
        self.act_disconnect.setEnabled(state != "disconnected")
        if self.window:
            self.window.show_state(state, self.icons[state])

def main():
    if "--version" in sys.argv[1:]:
        print(f"vpn-unipi {VERSION}")
        return 0

    # Se l'app è già aperta, mostra la sua finestra invece di avviarne un'altra
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_NONBLOCK)
    try:
        server.bind(INSTANCE_NAME)
    except OSError:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as other:
            other.connect(INSTANCE_NAME)
        return 0
    server.listen()

    app = QApplication(sys.argv)
    app.setApplicationName("VPN UniPi")
    app.setDesktopFileName("vpn-unipi")
    app.setQuitOnLastWindowClosed(False)

    ctl = VPNController()

    def on_second_launch():
        try:
            server.accept()[0].close()
        except OSError:
            return
        ctl.show_window()
    notifier = QSocketNotifier(server.fileno(), QSocketNotifier.Type.Read)
    notifier.activated.connect(on_second_launch)

    # Parte nel vassoio; la finestra si apre solo se serve
    if not QSystemTrayIcon.isSystemTrayAvailable() or not ctl.cfg.get("user"):
        ctl.show_window()
    else:
        QTimer.singleShot(3000, release_memory)
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())
