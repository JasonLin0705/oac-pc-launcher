# Server Order & Chaos – cosa manca (aggiornato al 10 dicembre 2026)

## Fatto e provato
Login, mondo, movimento, combattimento, bottino, borsa, equipaggiamento, mercanti, banca (anche l'acquisto di spazio), quest (anche le ricompense a scelta), mestiere unico scelto con la quest, crafting, cavalcature e abilità di cavalcare, pozioni, Drink, Reset Scroll, talenti, chat a canali, posta.

## PRIORITÀ: prima il gioco in solo (decisione del 9 dicembre 2026)
0. FATTO e provato – abilità di classe mancanti (skills.py): libri, ranghi, barra.
0. FATTO e provato – icone delle quest sulla mappa: la quest spuntata nel registro mostra una X rossa (parla con / azione singola) o un cerchio rosso (zona), le altre una pergamena; freccia azzurra a terra verso l'obiettivo. Corretto anche il registro che mostrava una sola quest dopo il login.
0. FATTO e provato – il pulsante Drop del registro quest (0x504 -> 0x511).
1. Giro delle mappe FATTO (10 dicembre): tutte le zone (High Forest, Middle Land, Under World, West Land, la città, Caligula Skygarden) e tutti i dungeon (Knahswahs Jail, Swamp Eye normale e leggendario, Eristar Temple, Sailen Lower City e Palace, Eidolon's Horizon) si caricano con mostri, NPC e oggetti. Under Realm ed Eternal Frostlund non esistono in questo client. Il giro si ripete con tools/giro.sh.
   Mancano invece:
   a. FATTO e provato (10 dicembre) – meccaniche dei boss (bosses.py): grida dal client, abilità vere per nome e animazione (colpo pesante, esplosione attorno al boss da schivare allontanandosi, colpo a terra da schivare spostandosi, dardo, veleno), rinforzi a soglie di vita, rabbia finale; vita e danno dei boss ridotti per il gioco da soli (world.py SOLO_BOSS_HP / SOLO_BOSS_DMG). Provato con il Boia di Knahswahs. Gli altri boss usano lo stesso sistema ma non sono ancora stati provati uno per uno; i mostri normali combattono ancora come prima. Corretto anche il pulsante d'attacco (pacchetto 0x200 ignorato dal server).
   b. Gruppi di mostri: creature_spawns col. 34 = capogruppo; i mostri di un gruppo dovrebbero attaccare insieme.
   c. FATTO e provato (10 dicembre) – modalità leggendaria (dungeon.py): menu Team > scheda Dungeon, frecce Normal/Legend e "Save settings" (si cambia solo fuori dai dungeon, resta salvata). In Legend i dungeon usano i mostri leggendari (livello 60-62, creature_spawns col. 35) e Swamp Eye porta alla sua mappa leggendaria. "Weekly progress" = boss leggendari uccisi questa settimana (limite 20, si azzera il lunedì); al limite i boss leggendari non danno bottino. Da fare: "Reset All Dungeons" (risposta del server non ancora nota), la barra "Exhaustion" (resta 0/0), le modalità "Challenge" (2-5) e il Dungeon Finder.
   d. Da provare: i passaggi a piedi verso Knahswahs, Eristar, Sailen ed Eidolon (finora provato solo Swamp Eye), le quest dei livelli alti.
1e. FATTO e provato (10 dicembre) – cavalcature selvatiche (wildmounts.py): una sola per mappa (High Forest e Middle Land), scelta con le probabilità delle varianti della tabella (es. 35/35/30, 45/45/10); i punti speciali (Glimmermoor Rangers' Stag, Buskin Howler Lion, ...) escono il 5% delle volte. Camminano sempre, anche senza giocatori vicini, su un giro attorno al loro punto di spawn (i percorsi originali non sono nel client: il giro è inventato ma sempre uguale). Le rare (varianti al 10% e speciali) si annunciano in chat. Catturata o uccisa: la prossima dopo 5 minuti; se nessuno la prende se ne va dopo 30 minuti. Comando di prova "selvatica [creatura]".
1f. FATTO e provato (10 dicembre) – pulsante di riordino (quadratini) di zaino e Storage Box: unisce le pile e ordina (armi, armature, consumabili, resto).
1g. FATTO e provato (10 dicembre) – scheda Attributi della finestra Character (stats.py): forza, agilità, resistenza, saggezza base per classe e livello (vita e danno restano quelli di prima), recupero vita, danno, critico, armatura. Le altre pagine della scheda (pallini in basso) non sono ancora state controllate.
1h. FATTO e provato (11 dicembre) – cavalcatura catturata: non va più nello zaino. Si accascia (0x106 vita 0, poi 0x204, poi 0x305 luccichio), resta lì e solo chi l'ha catturata può raccoglierla (clic: il primo la seleziona, il secondo apre il bottino se si è entro 3 unità, campo eroe +0x8858). Raccolta = sparisce e la prossima selvatica arriva dopo 300 s; non raccolta entro 5 minuti = sparisce. Se l'eroe si allontana o si teletrasporta, ricomparendo resta accasciata e luccicante (server.send_creature). Comando di prova `cattura` senza bersaglio usa la selvatica della mappa.
2. Oggetti non ancora utilizzabili: pergamene di teletrasporto, libri di sintesi, Energy Packet, fuochi d'artificio.
3. Il bagliore di Energy Field.
4. Lo scambio di posto tra oggetti nello zaino (pacchetto 0x321).
5. Il pulsante "Rispedisci" della posta.
6. Tutto quello che si nota giocando: va segnalato a Claude con una breve descrizione.

## DOPO: multigiocatore (per giocare con gli amici)
1. Vedere gli altri giocatori nel mondo (movimenti, equipaggiamento, cavalcature, combattimento).
2. Server raggiungibile da fuori (VPN tipo Tailscale o ZeroTier, porta aperta sul router oppure un VPS), con account per gli amici.
3. Gruppi (Team), gilde, sussurri (da provare), scambio, duelli/PvP, casa d'aste.

## Cosa dire a Claude la prossima volta
"Continua il server di Order & Chaos in D:\Games\Order & Chaos\myserver. Leggi la memoria e PROSSIMI_PASSI.md, poi continua con il gioco in solo (prima sezione). Le prove le fai tu con il personaggio Test."
