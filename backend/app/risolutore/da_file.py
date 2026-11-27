"""
Lettura degli esercizi da un file (PDF, Word, testo, Markdown, LaTeX, foto).

Il file viene letto con gli stessi strumenti del Magazzino, poi:
- il testo viene diviso nei singoli esercizi cercando le intestazioni tipiche:
  "Esercizio 1", "Es. 2", "3)", "4."...
- a parte vengono raccolte tutte le formule (quelle che il Magazzino ha scritto tra $...$),
  ignorando il testo: così anche da appunti o dispense senza esercizi numerati lo studente
  può scegliere la formula da analizzare.
"""

import re
import tempfile
from pathlib import Path

from app.magazzino.estrazione import estrai
from app.risolutore.interpreta import interpreta
from app.risolutore.modelli import ErroreRisolutore
from app.risolutore.scrittura import accorcia

# Inizio di un esercizio: "Esercizio 3", "Es. 3", "Problema 3", "3)", "3.", "(3)" a inizio riga
INTESTAZIONE = re.compile(
    r"^\s*(?:#+\s*)?(?:\*\*)?(?:(?:esercizio|es\.?|problema|quesito)\s*(?:n\.?\s*)?(\d+)|\(?(\d{1,2})[.)])(?!\d)",
    re.IGNORECASE | re.MULTILINE,
)

LUNGHEZZA_MASSIMA = 1200  # caratteri mostrati per ogni esercizio
MASSIMO_FORMULE = 60  # formule elencate al massimo (una dispensa intera ne può avere centinaia)

DESCRIZIONI = {
    "limite": "Limite", "derivata": "Derivata", "integrale": "Integrale", "serie": "Serie numerica",
    "edo": "Equazione differenziale", "gradiente": "Gradiente", "critici": "Punti critici",
    "vincolati": "Massimi e minimi vincolati", "doppio": "Integrale doppio",
}  # fmt: skip

# Una formula "da analizzare" contiene almeno un'operazione o una struttura matematica:
# le formule fatte di una sola lettera o di un solo numero ($x$, $f$, $2$) non le elenchiamo
STRUTTURA = re.compile(r"[=+\-*/^<>]|\\(?:frac|sqrt|int|iint|oint|sum|prod|lim|sin|cos|tan|ln|log|exp|arc\w+|partial|nabla)")


def leggi_file(nome_file: str, contenuto: bytes) -> dict:
    """
    Legge un file di esercizi. Restituisce un dizionario con:
    - esercizi: [{numero, testo}, ...] divisi con le intestazioni;
    - formule: [{numero, latex, contesto, testo, tipo, descrizione}, ...] tutte le formule trovate;
    - letto_con_ocr: True se il testo viene da una foto o da una scansione.
    """
    # Salviamo il file in una cartella temporanea solo per il tempo necessario a leggerlo
    with tempfile.TemporaryDirectory() as cartella:
        percorso = Path(cartella) / ("esercizi" + Path(nome_file).suffix.lower())
        percorso.write_bytes(contenuto)
        estrazione = estrai(percorso)
    testo = "\n".join(paragrafo for _, paragrafo in estrazione.paragrafi)
    return {
        "esercizi": dividi_in_esercizi(testo),
        "formule": trova_formule(testo),
        "letto_con_ocr": estrazione.letto_con_ocr,
    }


def leggi_esercizi(nome_file: str, contenuto: bytes) -> tuple[list[dict], bool]:
    """Solo gli esercizi e se il testo viene da una foto: (esercizi, letto_con_ocr)."""
    letto = leggi_file(nome_file, contenuto)
    return letto["esercizi"], letto["letto_con_ocr"]


def dividi_in_esercizi(testo: str) -> list[dict]:
    """Divide il testo negli esercizi numerati. Senza intestazioni, tutto il file è un esercizio."""
    inizi = list(INTESTAZIONE.finditer(testo))
    if not inizi:
        return [{"numero": 1, "testo": _accorcia(testo)}]

    esercizi = []
    for i, inizio in enumerate(inizi):
        fine = inizi[i + 1].start() if i + 1 < len(inizi) else len(testo)
        corpo = testo[inizio.end() : fine].strip(" .:-–\n\t*")
        if corpo:
            esercizi.append({"numero": int(inizio.group(1) or inizio.group(2)), "testo": _accorcia(corpo)})

    # Se i numeri si ripetono (es. più fogli nello stesso file) rinumeriamo da 1
    numeri = [e["numero"] for e in esercizi]
    if len(set(numeri)) != len(numeri):
        for posizione, esercizio in enumerate(esercizi, start=1):
            esercizio["numero"] = posizione
    return esercizi or [{"numero": 1, "testo": _accorcia(testo)}]


def trova_formule(testo: str) -> list[dict]:
    """
    Tutte le formule del testo (tra $...$), senza doppioni, ognuna con:
    - contesto: le parole che la precedono sulla stessa riga (per riconoscerla nell'elenco);
    - testo: ciò che va nel riquadro del Risolutore;
    - tipo e descrizione: cosa calcolare, se si capisce. Lo dice la formula stessa (un limite,
      un integrale...) oppure la frase che la precede ("Calcolare la derivata di $f(x)=...$").
      Se non si capisce (una funzione "da sola"), tipo è None e lo studente sceglie cosa farne.
    """
    formule: list[dict] = []
    viste: set[str] = set()
    for trovata in re.finditer(r"\$([^$]+)\$", testo):
        latex = trovata.group(1).strip()
        chiave = re.sub(r"\s+", "", latex)
        if chiave in viste or len(chiave) < 3 or not STRUTTURA.search(latex):
            continue
        viste.add(chiave)
        inizio_riga = testo.rfind("\n", 0, trovata.start()) + 1
        prima = re.sub(r"\$[^$]*\$", "…", testo[inizio_riga : trovata.start()]).strip(" :,.;")
        contesto = prima if len(prima) <= 80 else "…" + prima[-79:]

        # Prima la formula da sola, poi con la frase che la precede. Un risultato già scritto
        # (\lim ... = 1, \int ... = 1/3) lo togliamo: si calcola la parte a sinistra per verificarlo
        candidati = [latex] + ([f"{prima} ${latex}$"] if prima else [])
        if re.match(r"\s*\\(?:lim|int|iint|sum)(?![a-z])", latex) and "=" in latex:
            candidati.append(latex[: latex.rfind("=")])
        da_risolvere, tipo = latex, None
        for candidato in candidati:
            try:
                tipo = interpreta(candidato).tipo
                da_risolvere = candidato
                break
            except ErroreRisolutore:
                continue
            except Exception:  # una formula letta male non deve impedire di elencare le altre
                continue
        formule.append(
            {
                "numero": len(formule) + 1,
                "latex": latex,
                "contesto": contesto,
                "testo": da_risolvere,
                "tipo": tipo,
                "descrizione": DESCRIZIONI.get(tipo) if tipo else None,
            }
        )
        if len(formule) >= MASSIMO_FORMULE:
            break
    return formule


def _accorcia(testo: str) -> str:
    testo = re.sub(r"[ \t]+", " ", testo).strip()
    return accorcia(testo, LUNGHEZZA_MASSIMA)  # senza tagliare a metà una formula tra $...$
