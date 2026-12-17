# Server privato Order & Chaos Online 4.2.5

Server locale per il client Android 4.2.5a che gira sul launcher PC (`..`).
Basato sul server della 1.3 (copia di riferimento in `legacy13/`, l'originale non è stato toccato).

## Avvio

Lo avvia il launcher da solo (se non c'è `gamedata/hosts.txt`) e lo chiude con il gioco.
A mano: `python3 server.py` (serve solo la libreria standard di Python 3).

Ascolta su 127.0.0.1: HTTPS 8443, HTTP 8080 e 20001. Non serve essere root.
Al primo avvio crea il certificato TLS in `certs/` (`certgen.py`); account, token e log stanno in
`data/` e `logs/` (fuori da git).

Per un server su un altro PC: nel launcher copia `hosts.txt.example` in `gamedata/hosts.txt`
e metti l'indirizzo del server (manda tutti i `*.gameloft.com` lì e rimappa 80/443 su 8080/8443).

## Cosa c'è (dicembre 2026)

| File | Contenuto |
|---|---|
| `web.py` | server HTTP/HTTPS, log di ogni richiesta in `logs/` |
| `services.py` | servizi Gaia: eve (config/datacenters), pandora (locate), janus (authorize), config, storage |
| `gllive.py` | vecchio XPlayer (ServerConfig.php, GenericXPlayer_v1.php, iphone_subscription_player.php), come nella 1.3 |
| `glblob.py` | codifica dei parametri `b=` di XPlayer |
| `accounts.py` | account locali (dalla 1.3), creati al primo login |
| `certgen.py` | certificato TLS autofirmato generato al primo avvio |
| `legacy13/` | il server della 1.3 (riferimento per lobby e protocollo di gioco) |
| `tools/prova.sh` | prova automatica server + client (MEM=1800M per mettere un tetto alla RAM) |

Il client oggi arriva a: Termini d'uso → login → **selezione del personaggio** (`screens/selezione_personaggio_425.png`).

### Login
Nella schermata di login scrivi nome e password (la tastiera del PC funziona nei campi) e premi **Login**.
Il gioco manda a Janus `POST /authorize` con `username=gllive:<nome>`, `password`, `grant_type=password`:
se il nome non esiste l'account viene **creato al primo accesso** (`data/accounts.json`, stesso formato
e stesso `accounts.py` della 1.3; gli account della 1.3 sono stati copiati, quindi valgono le stesse password).
Password sbagliata = 401. Poi `iphone_subscription_player.php?action=verifytoken` restituisce
uuid/id/osptoken/lobbytoken, e il gioco chiede `getconsumedinfo` e `getusercharacter`.

Prossimo passo: creazione del personaggio e lobby (`legacy13/lobby.py`, protocollo GLXFaceBookLobby).
Da sapere: XPlayer `f=81` (chiesta dopo il login) per ora risponde errore; una risposta di successo
vuota fa crashare il client (gli serve qualche campo). Compare un popup vuoto con OK sopra la selezione.

## Prova automatica

```
OAC_TAPS="2300:250,597;2360:940,595;2700:1050,93" SHOT=300 tools/prova.sh 125 /tmp/oac-prova
```
Login automatico: aggiungere ai tocchi `2900:625,218;3050:625,303;3200:660,432` e
`OAC_KEYS="2950:nome;3100:password"` (testo scritto nel campo aperto, poi Invio).
`OAC_TAPS` = tocchi `fotogramma:x,y` (qui: spunta e Accetta dei termini, chiusura delle notizie).
`SHOT=N` salva un fotogramma ogni N in `gamedata/shot_*.rgba` (convertire con `../port/tools/rgba2png.py`).
