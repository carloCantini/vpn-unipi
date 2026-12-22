# VPN UniPi

Icona nel vassoio e finestra per collegarsi da Linux alla VPN dell'Università di Pisa, tramite SonicWall Connect Tunnel.

*Unofficial Linux tray app for the University of Pisa VPN. Issues in English are welcome.*

| Icona | Stato |
|---|---|
| 🟢 verde | connessa |
| 🔵 blu | connessione o riconnessione in corso |
| 🟠 arancione | non connessa |

Clic sinistro: apre o chiude la finestra. Clic destro: Connetti, Disconnetti, Esci.
A riposo non usa CPU: è il sistema ad avvisare l'app quando la rete cambia.

## Requisiti

1. Un PC **x86_64** (il client SonicWall per Linux esiste solo per questa architettura).
2. Il servizio VPN attivo sulle proprie credenziali: [autenticazione.unipi.it](https://autenticazione.unipi.it), sezione "Servizi".
3. **Java 11 o superiore** e il client **SonicWall Connect Tunnel** per Linux, seguendo la [guida di Ateneo](https://it.unipi.it/en/configurazioni/security-and-privacy/university-vpn/). È un programma proprietario: non è incluso qui e l'installer non lo scarica.

## Installazione

```sh
curl -fsSL https://raw.githubusercontent.com/carloCantini/vpn-unipi/main/install.sh | sh
```

Installa PyQt6 e `secret-tool` se mancano (apt, dnf, pacman o zypper) e copia l'app nella tua home. Lo stesso comando la aggiorna. Se preferisci, leggi prima [`install.sh`](install.sh).

Installazione provata su Debian, Ubuntu, Fedora, Arch e openSUSE Tumbleweed. La connessione è stata usata su Fedora con KDE.

**GNOME** non mostra le icone nel vassoio senza l'estensione [AppIndicator](https://extensions.gnome.org/extension/615/appindicator-support/) (su Ubuntu è già attiva). Senza vassoio l'app funziona come una normale finestra.

Per rimuoverla:

```sh
curl -fsSL https://raw.githubusercontent.com/carloCantini/vpn-unipi/main/install.sh | sh -s -- --uninstall
```

## Sicurezza: da sapere

- La password è salvata nel **portachiavi di sistema** (KWallet, GNOME Keyring o compatibili). Se non è disponibile, finisce **in chiaro** in `~/.config/vpn-unipi/config.json`, leggibile solo dal tuo utente: il "Registro Attività" lo segnala.
- Aggiornando dalla 1.0.0, la password viene spostata nel portachiavi al primo avvio.
- Viene passata al client come argomento: mentre il client è attivo, altri utenti **dello stesso computer** potrebbero leggerla nell'elenco dei processi. Non usare l'app su macchine condivise.
- Il certificato del server viene accettato automaticamente se il client chiede conferma con una domanda (y/n).

## Segnalare un problema

Apri una [issue](https://github.com/carloCantini/vpn-unipi/issues/new/choose) con distribuzione, desktop e testo del "Registro Attività". **Togli prima nome utente e dati personali**: le issue sono pubbliche.

## Sviluppo

```sh
python3 tests/test_app.py
```

I test usano un client finto e non toccano la VPN.

## Note

Progetto non ufficiale, non affiliato all'Università di Pisa né a SonicWall. Licenza [MIT](LICENSE).
Cerchi una versione da terminale? Vedi [MPiras055/unipi-vpn](https://github.com/MPiras055/unipi-vpn).
