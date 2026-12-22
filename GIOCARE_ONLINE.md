# Giocare a PokéVictoria online con gli amici

Niente server, niente account, niente costi. Uno di voi fa da **host** (la
partita gira sul suo PC), gli altri si collegano a lui scambiandosi dei
**codici** su Discord o WhatsApp. Fino a 10 giocatori (5 contro 5).

---

## 1. Preparazione (una volta sola, tutti)

1. Installa **Python 3.13** da <https://www.python.org/downloads/>.
   Durante l'installazione spunta **"Add python.exe to PATH"**.
2. Fatti mandare dall'host la cartella del gioco **PokéVictoria** (zip) e
   scompattala dove vuoi. Dovete avere tutti **la stessa versione**: se l'host
   aggiorna il gioco, rimandatevi la cartella.
3. Apri la cartella, clicca sulla barra dell'indirizzo, scrivi `cmd` e premi
   Invio. Nella finestra nera scrivi:

   ```bash
   python -m pip uninstall -y pygame
   python -m pip install -r requirements.txt
   ```

   Aspetta che finisca (scarica pygame-ce e aiortc, un paio di minuti). La prima
   riga toglie il vecchio pygame, se c'era: il gioco ora usa pygame-ce.
4. Avvia il gioco con un doppio clic su **`gioca.bat`**.
5. La prima volta il gioco ti chiede il **nickname** (il nome che vedranno gli
   altri) e l'**immagine profilo**, scelta fra i Pokémon leggendari. Restano
   salvati sul tuo PC; per cambiarli premi **P** nel menu.

> La prima volta Windows potrebbe chiedere se Python può usare la rete:
> rispondi **Consenti** (anche "reti private").

---

## 2. Se sei l'AMICO (ti unisci)

1. Nel menu premi **U** ("Unisciti online").
2. L'host ti manda un codice che inizia con **`PKO`**. Copialo tutto.
3. Nel gioco premi **Incolla il codice** (o `Ctrl+V`): la risposta si prepara da
   sola, ci vuole al massimo qualche secondo.
4. Premi **Copia la risposta** (un codice che inizia con **`PKA`**) e mandala
   all'host nella chat.
5. Aspetta: appena l'host incolla la tua risposta sei dentro la lobby.
   Hai qualche minuto di tempo, non serve correre.
6. Nella lobby scegli il posto (sezione 3) e premi **Sono pronto** (SPAZIO).
   Il Pokémon non si sceglie qui: quando l'host avvia si passa al **draft**
   (sezione 3bis).

## 3. Se sei l'HOST (ospiti la partita)

1. Nel menu scegli la mappa (3v3 o 5v5) e premi **O** ("Ospita online").
2. In basso, in **Invita gli amici**, clicca **Amico 1**, premi **Copia il codice**
   e mandalo al primo amico. Ripeti con Amico 2 per il secondo, e così via:
   **un codice diverso per ogni amico**.
3. Quando l'amico ti rimanda la sua risposta (`PKA...`), copiala e premi
   **Incolla la risposta** (o `Ctrl+V`): il gioco capisce da solo di chi è.
4. L'amico compare in una delle due squadre. La × accanto al nome lo toglie.
5. Scegli il posto e premi **Sono pronto**. Quando lo sono tutti premi
   **Avvia il draft** (INVIO).

**Squadre e ruoli**: ogni squadra ha un posto per ruolo (Top, Giungla, Mid, Bottom
e, nel 5v5, Support). Clicca un posto libero per metterti lì, anche nell'altra
squadra (tasti: 1-5 ruolo, T squadra). I bot prendono i posti rimasti, con un
Pokémon adatto. Nel 3v3 i posti sono quattro per tre giocatori: uno resta scoperto.
Chi sta in **Giungla** ha lo Smite, qualunque Pokémon scelga.

Durante la partita l'host può premere **F2** per vedere gli slot.

## 3bis. Il draft (scelta dei Pokémon, solo online)

Si sceglie **a turno**, e un Pokémon preso non lo può prendere nessun altro.

- **3v3**: uno a testa, comincia il primo BLU: B1, R1, B2, R2, B3, R3.
- **5v5**: B1, poi R1 R2, B2 B3, R3 R4, B4 B5, e per ultimo R5.

Al tuo turno: frecce o mouse per guardare (gli altri vedono la tua anteprima),
**INVIO** o doppio clic per confermare. Hai **30 secondi**: se scadono prendi
il Pokémon che stavi guardando (o uno a caso). Se siete meno di 3 o 5 per
squadra, i turni dei bot si saltano e, quando tutti i giocatori hanno scelto,
**i bot prendono insieme un Pokémon adatto al loro ruolo** fra quelli rimasti. Chi esce
durante il draft viene sostituito da un bot.

In giocatore singolo non c'è draft: il Pokémon lo scegli prima della partita.

---

## 4. Problemi comuni

| Cosa vedi | Cosa fare |
|---|---|
| **"Connessione fallita: probabilmente NAT simmetrico..."** | La rete di uno dei due blocca le connessioni dirette (succede con alcune reti aziendali/universitarie, hotspot del telefono, alcuni operatori). Provate da un'altra rete (es. il Wi-Fi di casa invece dell'hotspot). Se non va mai, serve un server TURN: chiedete a chi gestisce il gioco. |
| **"Risposta vecchia o di un'altra offerta"** | L'host ha rigenerato il codice. L'amico deve rifare il punto 2 col codice nuovo. |
| **"Versione del gioco diversa"** | Fatevi rimandare la cartella dall'host. |
| **Un amico cade durante la partita** | Il suo Pokémon resta fermo dov'è (si può ancora colpire). L'host preme **F2** → **Crea un nuovo codice** per lui e lo rimanda all'amico, che rifà i passi della sezione 2: rientra con lo stesso Pokémon. |
| **Cade l'host** | La partita finisce per tutti con un messaggio. Si torna al menu con INVIO. |
| **"Manca aiortc"** | Rifai il punto 3 della preparazione. |

## 5. Comandi in partita

- **Clic destro**: muoviti. **Clic sinistro** su un nemico: attacca.
- **Q W E R** (tieni premuto, poi rilascia): mosse. **Ctrl + Q/W/E/R**: alza il grado.
- **P**: negozio (in base). **B**: torna in base. **Y**: blocca/sblocca la telecamera.
- **F3**: mostra o nasconde le info di rete (ping, pacchetti persi...).
- **ESC**: chiude il negozio; se non c'è nulla di aperto apre le opzioni (ESC di
  nuovo le chiude). Per uscire: **Esci dalla partita** nelle opzioni (se sei
  l'host, chiude la partita per tutti).

---

## 6. Verifica della partita (anti-cheat)

A fine partita il gioco degli amici **rifà da solo tutta la partita** con il
registro mandato dall'host e la confronta con quello che aveva visto dal vivo.
In alto compare l'esito:

- **Partita verificata**: danni, oro, ricariche, tiri casuali e comandi tornano.
- **VERIFICA FALLITA**: qualcosa non torna (host modificato, oppure un errore
  del gioco: fate uno screenshot del messaggio, col minuto indicato).
- **Partita non verificabile**: host e amico hanno versioni o sistemi diversi.

L'host non deve chiudere il gioco appena finisce la partita: il registro ci
mette qualche secondo ad arrivare. La verifica **non** può scoprire un host che
si limita a guardare tutta la mappa, né chi usa script.

### Per i curiosi: come funziona

La connessione è **WebRTC** (la stessa tecnologia delle videochiamate): i PC si
parlano direttamente, i server STUN pubblici di Google e Cloudflare servono solo
a scoprire il proprio indirizzo Internet. I codici `PKO`/`PKA` sono la
"presentazione" dei due PC, compressa. La partita gira solo sul PC dell'host;
gli altri mandano i comandi e ricevono 20 aggiornamenti al secondo, con solo
quello che la propria squadra può vedere. Il codice è in `net/`.

Per provare tutto su un solo PC: `python tools/net_local_test.py` (test
automatico) oppure `python tools/net_local_test.py --windows` (due finestre).
