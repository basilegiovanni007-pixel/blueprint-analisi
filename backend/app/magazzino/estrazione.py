"""
Estrazione del testo dai file caricati.

Il risultato è una lista di "paragrafi": coppie (pagina, testo).
La pagina è un numero per i PDF e None per gli altri formati.

Foto e pagine scansionate non contengono testo "vero", solo pixel: per quelle usiamo
il riconoscimento della scrittura (OCR, vedi ocr.py). Nei PDF lo usiamo solo sulle
pagine che ne hanno bisogno, così un PDF misto (pagine scritte al computer e pagine
scansionate) viene letto nel modo migliore pagina per pagina.
"""

import re
from dataclasses import dataclass
from pathlib import Path

import docx  # libreria python-docx
import pymupdf  # legge i PDF
from PIL import Image, UnidentifiedImageError

from app import config
from app.magazzino.formule_word import W, testo_con_formule
from app.magazzino import formule
from app.magazzino.ocr import OcrNonDisponibile, raggruppa_in_paragrafi, riconosci

# Un paragrafo estratto: (numero di pagina oppure None, testo)
Paragrafo = tuple[int | None, str]

# Una pagina di PDF con meno di così tanti caratteri di testo viene trattata come scansione
MINIMO_CARATTERI_PAGINA = 25
RISOLUZIONE_SCANSIONE = 200  # punti per pollice con cui "fotografiamo" una pagina scansionata
AFFIDABILITA_BASSA = 0.8  # sotto questa soglia avvisiamo lo studente che la lettura è incerta


@dataclass
class Estrazione:
    paragrafi: list[Paragrafo]
    letto_con_ocr: bool = False  # True se almeno una parte viene da foto o scansioni
    pagine_ocr: int = 0
    affidabilita: float | None = None  # sicurezza media dell'OCR (da 0 a 1), se usato
    ocr_tentato: bool = False  # True se abbiamo provato a leggere almeno un'immagine (anche senza risultato)
    pagine_formule: int = 0  # pagine di PDF in cui le formule sono state lette dall'immagine

    @property
    def lettura_incerta(self) -> bool:
        return self.affidabilita is not None and self.affidabilita < AFFIDABILITA_BASSA


class FileIlleggibile(Exception):
    """Errore sollevato quando da un file non si riesce a ricavare testo."""


def estrai(percorso: Path) -> Estrazione:
    """Sceglie il metodo giusto in base all'estensione del file."""
    estensione = percorso.suffix.lower()
    try:
        if estensione == ".pdf":
            estrazione = _da_pdf(percorso)
        elif estensione in config.ESTENSIONI_IMMAGINE:
            estrazione = _da_immagine(percorso)
        elif estensione == ".docx":
            estrazione = Estrazione(_da_docx(percorso))
        elif estensione in {".txt", ".md", ".tex"}:
            estrazione = Estrazione(_da_testo(percorso))
        else:
            raise FileIlleggibile(f"Formato {estensione} non supportato.")
    except (FileIlleggibile, OcrNonDisponibile):
        raise
    except Exception as errore:
        # Qualsiasi altro problema (file rovinato, protetto da password...)
        raise FileIlleggibile(f"Non riesco a leggere il file: {errore}") from errore

    # Teniamo solo i paragrafi che contengono davvero qualcosa
    estrazione.paragrafi = [(pagina, testo.strip()) for pagina, testo in estrazione.paragrafi if testo.strip()]

    if not estrazione.paragrafi:
        if estrazione.ocr_tentato:
            raise FileIlleggibile(
                "Non sono riuscito a leggere il testo di questa foto o scansione. Prova con un'immagine più "
                "nitida: il foglio dritto e intero nell'inquadratura, buona luce, senza ombre."
            )
        raise FileIlleggibile("Il file è vuoto.")
    return estrazione


def estrai_paragrafi(percorso: Path) -> list[Paragrafo]:
    """Come estrai(), ma restituisce solo i paragrafi."""
    return estrai(percorso).paragrafi


def _da_immagine(percorso: Path) -> Estrazione:
    try:
        immagine = Image.open(percorso)
        immagine.load()
    except UnidentifiedImageError as errore:
        raise FileIlleggibile("Non riesco ad aprire questa immagine: il file potrebbe essere rovinato.") from errore
    letto = riconosci(immagine)
    return Estrazione(
        [(None, p) for p in letto.paragrafi],
        letto_con_ocr=True,
        pagine_ocr=1,
        affidabilita=letto.affidabilita,
        ocr_tentato=True,
    )


def _da_pdf(percorso: Path) -> Estrazione:
    paragrafi: list[Paragrafo] = []
    pagine_ocr, sicurezze, tentato, pagine_formule = 0, [], False, 0
    # Leggiamo il file in memoria: così Windows non lo tiene "occupato" se qualcosa va storto
    with pymupdf.open(stream=percorso.read_bytes(), filetype="pdf") as pdf:
        for numero, pagina in enumerate(pdf, start=1):
            # get_text("blocks") restituisce il testo già raggruppato in paragrafi.
            # Ogni elemento è (x0, y0, x1, y1, testo, numero_blocco, tipo); tipo 0 = testo.
            blocchi = [b for b in pagina.get_text("blocks") if b[6] == 0]
            if sum(len(b[4].strip()) for b in blocchi) >= MINIMO_CARATTERI_PAGINA:
                # Pagina con formule: il testo del PDF le "appiattisce" (x2 invece di x², il
                # numeratore e il denominatore su due righe), quindi le leggiamo dall'immagine
                if _ha_matematica(pagina) and (con_formule := _pagina_con_formule(pagina)):
                    paragrafi.extend((numero, testo) for _, testo in con_formule)
                    pagine_formule += 1
                    continue
                for blocco in blocchi:
                    # Dentro un paragrafo il PDF va a capo a ogni riga: uniamo le righe
                    paragrafi.append((numero, re.sub(r"\s*\n\s*", " ", blocco[4])))
                continue

            # Pagina senza testo: è una scansione. La "fotografiamo" e usiamo l'OCR.
            tentato = True
            foto = pagina.get_pixmap(dpi=RISOLUZIONE_SCANSIONE)
            immagine = Image.frombytes("RGB", (foto.width, foto.height), foto.samples)
            letto = riconosci(immagine)
            paragrafi.extend((numero, p) for p in letto.paragrafi)
            if letto.paragrafi:
                pagine_ocr += 1
                sicurezze.append(letto.affidabilita)
    return Estrazione(
        paragrafi,
        letto_con_ocr=pagine_ocr > 0,
        pagine_formule=pagine_formule,
        pagine_ocr=pagine_ocr,
        affidabilita=round(sum(sicurezze) / len(sicurezze), 3) if sicurezze else None,
        ocr_tentato=tentato,
    )


def _da_docx(percorso: Path) -> list[Paragrafo]:
    """
    I paragrafi di un file Word, comprese le tabelle e le equazioni (tradotte in LaTeX tra $,
    vedi formule_word.py: la libreria docx da sola le perderebbe).
    """
    documento = docx.Document(str(percorso))
    return [(None, testo_con_formule(paragrafo)) for paragrafo in documento.element.body.iter(W + "p")]


def _da_testo(percorso: Path) -> list[Paragrafo]:
    dati = percorso.read_bytes()
    # Proviamo la codifica moderna (UTF-8); se fallisce usiamo quella vecchia di Windows
    try:
        testo = dati.decode("utf-8")
    except UnicodeDecodeError:
        testo = dati.decode("cp1252", errors="replace")
    # I paragrafi sono separati da una o più righe vuote
    return [(None, pezzo) for pezzo in re.split(r"\n\s*\n", testo)]


# ---------- PDF scritti al computer con formule ----------

# Font usati per la matematica da LaTeX (Computer Modern, AMS), Word (Cambria Math) e altri
FONT_MATEMATICI = ("cmmi", "cmsy", "cmex", "msam", "msbm", "math", "symbol", "mt extra", "stix", "esint", "rsfs", "euler", "eufm")
SIMBOLI_MATEMATICI = set("√∫∑∏∞≤≥≠→⇒⇔∂∇±∓∈∉⊂⊆∪∩∀∃αβγδεθλμπρσφωΔΩ")
RISOLUZIONE_FORMULE = 200  # punti per pollice con cui "fotografiamo" la pagina per leggere le formule


def _ha_matematica(pagina) -> bool:
    """
    Una pagina con testo "vero" contiene formule? Indizi: font matematici, simboli come √ ∫ ∑,
    caratteri piccoli e rialzati (esponenti) e righe orizzontali corte (linee di frazione).
    """
    dimensioni, piccoli = [], 0
    for blocco in pagina.get_text("dict")["blocks"]:
        for riga in blocco.get("lines", []):
            for pezzo in riga["spans"]:
                testo = pezzo["text"].strip()
                if not testo:
                    continue
                if any(nome in pezzo["font"].lower() for nome in FONT_MATEMATICI):
                    return True
                if SIMBOLI_MATEMATICI & set(testo):
                    return True
                dimensioni.append(pezzo["size"])
                if pezzo["flags"] & 1:  # carattere in apice (es. l'esponente di x²)
                    piccoli += 1
    if piccoli:
        return True
    if dimensioni:
        normale = sorted(dimensioni)[len(dimensioni) // 2]
        if sum(1 for d in dimensioni if d < 0.75 * normale) >= 2:
            return True
    # Linee di frazione: segmenti orizzontali corti disegnati in mezzo al testo
    for disegno in pagina.get_drawings():
        for elemento in disegno["items"]:
            if elemento[0] == "l":
                inizio, fine = elemento[1], elemento[2]
                if abs(inizio.y - fine.y) < 0.5 and 3 < abs(fine.x - inizio.x) < pagina.rect.width / 3:
                    return True
    return False


def _pagina_con_formule(pagina) -> list[Paragrafo] | None:
    """
    Legge una pagina di PDF che contiene formule: le formule con i modelli per la matematica
    (dall'immagine della pagina), il resto dal testo del PDF, che è esatto. Restituisce None
    se i modelli non ci sono o non trovano formule: allora si legge la pagina come prima.
    """
    scala = RISOLUZIONE_FORMULE / 72  # da punti del PDF a pixel dell'immagine
    foto = pagina.get_pixmap(dpi=RISOLUZIONE_FORMULE)
    immagine = Image.frombytes("RGB", (foto.width, foto.height), foto.samples)
    try:
        riquadri = formule.trova(immagine)
    except formule.ModelliNonDisponibili:
        return None
    if not riquadri:
        return None

    parole = pagina.get_text("words")  # (x0, y0, x1, y1, parola, blocco, riga, numero)

    def dentro(parola, riquadro) -> bool:
        cx, cy = (parola[0] + parola[2]) / 2 * scala, (parola[1] + parola[3]) / 2 * scala
        return riquadro.x0 - 2 <= cx <= riquadro.x1 + 2 and riquadro.y0 - 2 <= cy <= riquadro.y1 + 2

    # Le formule "semplici" (una lettera, x = 2...) il PDF le contiene già bene: leggiamo con
    # il modello solo quelle con struttura (frazioni, esponenti, radici, simboli matematici)
    da_leggere = []
    for riquadro in riquadri:
        contenute = [p for p in parole if dentro(p, riquadro)]
        testo = " ".join(p[4] for p in contenute)
        if riquadro.isolata or not contenute or SIMBOLI_MATEMATICI & set(testo) or _ha_struttura(pagina, riquadro, scala):
            da_leggere.append(riquadro)
    letture = formule.leggi([_ritaglio(immagine, r) for r in da_leggere]) if da_leggere else []
    buone = [(r, letta) for r, letta in zip(da_leggere, letture) if formule.accettabile(letta)]
    if not buone:
        return None

    # Il testo del PDF, tolte le parole che stanno dentro una formula letta: ogni riga viene
    # spezzata dove c'era la formula, così la formula torna al suo posto tra i pezzi di testo
    pezzi: list[tuple[float, float, float, str]] = []
    corrente: list = []

    def chiudi() -> None:
        if corrente:
            x0, y0 = min(p[0] for p in corrente), min(p[1] for p in corrente)
            y1 = max(p[3] for p in corrente)
            pezzi.append((x0, y0, y1 - y0, " ".join(p[4] for p in corrente)))
            corrente.clear()

    riga_precedente = None
    for parola in sorted(parole, key=lambda p: (p[5], p[6], p[7])):
        if (parola[5], parola[6]) != riga_precedente:
            chiudi()
            riga_precedente = (parola[5], parola[6])
        if any(dentro(parola, r) for r, _ in buone):
            chiudi()
        else:
            corrente.append(parola)
    chiudi()
    for riquadro, letta in buone:
        pezzi.append((riquadro.x0 / scala, riquadro.y0 / scala, (riquadro.y1 - riquadro.y0) / scala, f"${letta.latex}$"))
    return [(None, p) for p in raggruppa_in_paragrafi(pezzi)]


def _ha_struttura(pagina, riquadro, scala: float) -> bool:
    """Dentro il riquadro ci sono caratteri di dimensioni diverse (esponenti) o righe disegnate (frazioni)?"""
    import pymupdf as _pymupdf

    zona = _pymupdf.Rect(riquadro.x0 / scala, riquadro.y0 / scala, riquadro.x1 / scala, riquadro.y1 / scala)
    dimensioni = set()
    for blocco in pagina.get_text("dict", clip=zona)["blocks"]:
        for riga in blocco.get("lines", []):
            for pezzo in riga["spans"]:
                if pezzo["text"].strip():
                    dimensioni.add(round(pezzo["size"]))
    if len(dimensioni) > 1:
        return True
    # (le linee di frazione hanno altezza zero: allarghiamo un poco il loro rettangolo)
    return any(zona.intersects(disegno["rect"] + (-1, -1, 1, 1)) for disegno in pagina.get_drawings())


def _ritaglio(immagine: Image.Image, riquadro) -> Image.Image:
    bordo = 0.12 * max(riquadro.y1 - riquadro.y0, 10)
    return immagine.crop(
        (
            max(0, round(riquadro.x0 - bordo)),
            max(0, round(riquadro.y0 - bordo)),
            min(immagine.width, round(riquadro.x1 + bordo)),
            min(immagine.height, round(riquadro.y1 + bordo)),
        )
    )
