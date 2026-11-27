"""
Riconoscimento del testo nelle immagini (OCR): foto di appunti scritti a mano,
pagine scansionate, screenshot.

Usiamo RapidOCR: gratuito, funziona senza internet e gira sulla stessa libreria
(onnxruntime) che Blueprint usa già per la ricerca. I modelli (circa 20 MB) sono
inclusi nel programma.

Come funziona, in breve:
1. un primo modello trova dove sono le righe di testo nell'immagine;
2. un secondo modello legge ogni riga;
3. noi rimettiamo insieme le righe in paragrafi, guardando quanto sono distanti.

Le formule (frazioni, radici, esponenti...) le legge un secondo modello fatto apposta per
la matematica (vedi formule.py), che le scrive in LaTeX.

Limiti da conoscere: la scrittura a mano ordinata viene letta bene, quella in corsivo
molto legato peggio; anche le formule scritte a mano non sono sempre perfette. Per questo
l'app chiede allo studente di controllare il testo riconosciuto.
"""

import logging
import re
import statistics
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from app.magazzino import formule

# Le foto degli iPhone sono in formato HEIC: questa libreria (se c'è) insegna a Pillow a leggerle
try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover - senza la libreria le foto HEIC vengono rifiutate
    pass

LATO_MASSIMO = 2600  # le foto molto grandi vengono rimpicciolite: si legge meglio e più in fretta
LATO_MINIMO = 1100  # quelle molto piccole vengono ingrandite
SOGLIA_RIGA = 0.5  # sotto questa sicurezza (da 0 a 1) una riga viene scartata: quasi sempre è rumore


@dataclass
class TestoRiconosciuto:
    paragrafi: list[str]
    affidabilita: float  # media della sicurezza delle righe lette, da 0 a 1
    formule: int = 0  # quante formule sono state lette con i modelli per la matematica


class OcrNonDisponibile(Exception):
    """La libreria di OCR non è installata (succede solo in installazioni incomplete)."""


_motore = None
_lucchetto = threading.Lock()


def _prepara_motore():
    """Carica i modelli una volta sola (la prima lettura impiega un secondo in più)."""
    global _motore
    with _lucchetto:
        if _motore is None:
            try:
                from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
            except ImportError as errore:
                raise OcrNonDisponibile("Il riconoscimento del testo nelle foto non è installato.") from errore
            # RapidOCR scrive molti messaggi tecnici: mostriamo solo gli avvisi importanti
            logging.getLogger("RapidOCR").setLevel(logging.WARNING)
            # Per leggere usiamo il modello delle lingue con alfabeto latino: nelle prove su scritture
            # "a mano" riconosce molte più parole del modello predefinito (cinese/inglese), legge
            # bene gli accenti italiani (è, più, così) e separa correttamente le parole.
            _motore = RapidOCR(
                params={
                    "Rec.lang_type": LangRec.LATIN,
                    "Rec.ocr_version": OCRVersion.PPOCRV5,
                    "Rec.model_type": ModelType.MOBILE,
                    # Il controllo dell'orientamento delle singole righe è spento: sugli appunti
                    # scritti a mano scambiava per capovolte righe dritte e le rovinava
                    # (provato su una vera lezione scritta con la tavoletta). La foto intera
                    # viene comunque raddrizzata grazie alle informazioni salvate dal telefono.
                    "Global.use_cls": False,
                }
            )
    return _motore


def prepara_immagine(immagine: Image.Image) -> Image.Image:
    """Raddrizza la foto (orientamento salvato dal telefono) e la porta a una dimensione comoda."""
    immagine = ImageOps.exif_transpose(immagine).convert("RGB")
    lato = max(immagine.size)
    if lato > LATO_MASSIMO:
        scala = LATO_MASSIMO / lato
    elif lato < LATO_MINIMO:
        scala = LATO_MINIMO / lato
    else:
        return immagine
    return immagine.resize((round(immagine.width * scala), round(immagine.height * scala)), Image.LANCZOS)


# Piccole correzioni di errori tipici dell'OCR:
# - lettere con accento acuto che in italiano non esistono ("límite" invece di "limite");
# - la "x" scritta a mano letta come segno di moltiplicazione "×".
CORREZIONI = str.maketrans({"í": "i", "ú": "u", "á": "a", "Í": "I", "Ú": "U", "Á": "A", "×": "x"})


def _righe_visive(pezzi: list[tuple[float, float, float, str]]) -> list[tuple[float, float, str]]:
    """
    L'OCR a volte divide una stessa riga del foglio in più pezzi (es. il testo e una formula).
    Rimettiamo insieme i pezzi alla stessa altezza, da sinistra a destra.
    Ogni pezzo è (x a sinistra, y in alto, altezza, testo); il risultato (y, altezza, testo).
    """
    pezzi = sorted(pezzi, key=lambda p: p[1] + p[2] / 2)
    gruppi: list[list[tuple[float, float, float, str]]] = []
    for pezzo in pezzi:
        centro = pezzo[1] + pezzo[2] / 2
        if gruppi:
            ultimo = gruppi[-1]
            centro_riga = statistics.fmean(p[1] + p[2] / 2 for p in ultimo)
            minima = min(pezzo[2], min(p[2] for p in ultimo))
            # Stessa riga se i centri sono vicini, oppure se i riquadri si sovrappongono molto in
            # altezza: serve per le formule alte (frazioni) accanto a testo normale
            sovrapposizione = min(pezzo[1] + pezzo[2], max(p[1] + p[2] for p in ultimo)) - max(pezzo[1], min(p[1] for p in ultimo))
            if abs(centro - centro_riga) < 0.5 * minima or sovrapposizione >= 0.6 * minima:
                ultimo.append(pezzo)
                continue
        gruppi.append([pezzo])
    righe = []
    for gruppo in gruppi:
        gruppo.sort(key=lambda p: p[0])
        alto = min(p[1] for p in gruppo)
        righe.append((alto, max(p[1] + p[2] for p in gruppo) - alto, " ".join(p[3] for p in gruppo)))
    return righe


def raggruppa_in_paragrafi(pezzi: list[tuple[float, float, float, str]]) -> list[str]:
    """
    Unisce le righe lette in paragrafi. Ogni pezzo è (x a sinistra, y in alto, altezza, testo).

    Guardiamo il "passo" tra una riga e la successiva (distanza tra i loro inizi): dentro un
    paragrafo è regolare, mentre una riga lasciata vuota lo rende molto più grande.
    (I riquadri trovati dall'OCR sono più alti della scritta e si sovrappongono tra righe
    vicine: per questo non conviene misurare lo spazio vuoto tra un riquadro e l'altro.)
    """
    righe = _righe_visive(pezzi)
    if not righe:
        return []
    passi = [b[0] - a[0] for a, b in zip(righe, righe[1:])]
    # Il passo normale è quello tipico del foglio. Con poche righe la mediana non è affidabile:
    # usiamo il passo più piccolo, senza superare l'altezza di una riga.
    if len(passi) >= 3:
        passo_normale = statistics.median(passi)
    elif passi:
        passo_normale = min(min(passi), statistics.median(r[1] for r in righe))
    else:
        passo_normale = 0
    paragrafi: list[list[str]] = [[righe[0][2]]]
    for passo, riga in zip(passi, righe[1:]):
        if passo > 1.5 * passo_normale:
            paragrafi.append([])
        paragrafi[-1].append(riga[2])
    # Le righe restano su righe separate: così si vede la struttura degli appunti
    # e le intestazioni come "Esercizio 2" restano a inizio riga
    return ["\n".join(p) for p in paragrafi]


def riconosci(immagine: Image.Image, con_formule: bool = True) -> TestoRiconosciuto:
    """
    Legge il testo di un'immagine e lo restituisce diviso in paragrafi.
    Le formule (frazioni, radici, esponenti...) vengono lette a parte, con i modelli per la
    matematica (vedi formule.py), e finiscono nel testo in LaTeX tra due $.
    """
    pagina = prepara_immagine(immagine)
    caselle = _leggi_testo(pagina)
    sicurezze = [c.sicurezza for c in caselle if any(ch.isalpha() for ch in c.testo)]

    trovate = []
    if con_formule and _sembra_stampato(sicurezze):
        # Documento stampato: il modello che trova le formule è affidabile. Le leggiamo e poi
        # rileggiamo il testo con le formule coperte di bianco, così non vengono lette due volte.
        trovate = _formule_stampate(pagina)
        if trovate:
            coperta = pagina.copy()
            disegno = ImageDraw.Draw(coperta)
            for riquadro, _ in trovate:
                disegno.rectangle([riquadro.x0 - 2, riquadro.y0 - 2, riquadro.x1 + 2, riquadro.y1 + 2], fill="white")
            caselle = _leggi_testo(coperta)
    if con_formule:
        caselle = _formule_a_mano(pagina, caselle)
    # Le righe senza nemmeno una lettera (es. "-1 -0.5 0" sugli assi di un grafico) non servono
    pezzi = [(c.x0, c.y0, c.y1 - c.y0, c.testo) for c in caselle if c.formula or any(ch.isalpha() for ch in c.testo)]
    pezzi += [(r.x0, r.y0, r.y1 - r.y0, f"${letta.latex}$") for r, letta in trovate]
    return TestoRiconosciuto(
        paragrafi=raggruppa_in_paragrafi(pezzi),
        affidabilita=round(statistics.fmean(sicurezze), 3) if sicurezze else (0.9 if trovate else 0.0),
        formule=len(trovate) + sum(1 for c in caselle if c.formula),
    )


def _leggi_testo(pagina: Image.Image) -> list["_Casella"]:
    """I pezzi di testo letti dall'OCR, ognuno con il suo riquadro."""
    risultato = _prepara_motore()(np.array(pagina))
    caselle = []
    for riquadro, testo, sicurezza in zip(
        risultato.boxes if risultato.boxes is not None else [], risultato.txts or [], risultato.scores or []
    ):
        if sicurezza < SOGLIA_RIGA or not testo.strip():
            continue
        # Il riquadro è dato dai suoi quattro angoli: ci servono i bordi
        xs, ys = [punto[0] for punto in riquadro], [punto[1] for punto in riquadro]
        caselle.append(_Casella(min(xs), min(ys), max(xs), max(ys), testo.strip().translate(CORREZIONI), float(sicurezza)))
    return caselle


# ---------- formule ----------

SICUREZZA_STAMPATO = 0.88  # un testo stampato viene letto con sicurezza media più alta di così


def _sembra_stampato(sicurezze: list[float]) -> bool:
    """La pagina è stampata (o scritta al computer)? L'OCR la legge con grande sicurezza."""
    return len(sicurezze) >= 3 and statistics.fmean(sicurezze) >= SICUREZZA_STAMPATO


@dataclass
class _Casella:
    """Un pezzo di testo trovato dall'OCR, con il suo riquadro (o una formula che lo sostituisce)."""

    x0: float
    y0: float
    x1: float
    y1: float
    testo: str
    sicurezza: float
    formula: bool = False

    @property
    def altezza(self) -> float:
        return self.y1 - self.y0


def _formule_stampate(pagina: Image.Image) -> list:
    """Le formule trovate dal modello apposito (molto affidabile sui documenti stampati)."""
    try:
        riquadri = formule.trova(pagina)
        if not riquadri:
            return []
        letture = formule.leggi([_ritaglia(pagina, r.x0, r.y0, r.x1, r.y1, margine=0.1) for r in riquadri])
    except formule.ModelliNonDisponibili:
        return []
    return [
        (riquadro, letta)
        for riquadro, letta in zip(riquadri, letture)
        if formule.accettabile(letta)
    ]


# Caratteri tipici delle formule scritte a mano (come li legge l'OCR del testo)
CARATTERI_FORMULA = set("=+-*/^()[]{}<>|'∈∀∃√∫∑→≤≥≠_\\$0123456789")


def _sembra_formula_a_mano(testo: str) -> bool:
    """Un pezzo letto dall'OCR "sa di formula": molti simboli e cifre, poche parole vere."""
    pieni = testo.replace(" ", "")
    if not pieni:
        return False
    if "$" in testo or "\\" in testo:  # l'OCR del testo ha già intuito che c'era matematica
        return True
    simboli = sum(1 for c in pieni if c in CARATTERI_FORMULA)
    parole = re.findall(r"[A-Za-zÀ-ÿ]{4,}", testo)
    return simboli / len(pieni) >= 0.3 or ("=" in testo and len(parole) <= 2)


def _vicine(a: _Casella, b: _Casella) -> bool:
    """Due pezzi della stessa formula: sulla stessa riga e vicini, oppure uno sopra l'altro (frazioni)."""
    h = min(a.altezza, b.altezza)
    sovrapposti_y = min(a.y1, b.y1) - max(a.y0, b.y0)
    distanza_x = max(a.x0, b.x0) - min(a.x1, b.x1)
    if sovrapposti_y >= 0.3 * h and distanza_x <= 2.0 * h:
        return True
    sovrapposti_x = min(a.x1, b.x1) - max(a.x0, b.x0)
    distanza_y = max(a.y0, b.y0) - min(a.y1, b.y1)
    return sovrapposti_x >= 0.3 * min(a.x1 - a.x0, b.x1 - b.x0) and distanza_y <= 0.8 * h


def _formule_a_mano(pagina: Image.Image, caselle: list[_Casella]) -> list[_Casella]:
    """
    Nella scrittura a mano il modello che trova le formule sbaglia spesso. Usiamo un'altra
    strada: i pezzi letti dall'OCR che "sanno di formula" vengono uniti ai vicini (anche a
    quelli sopra e sotto: numeratore e denominatore) e il gruppo viene riletto come formula.
    Se la lettura è sicura e sembra davvero matematica, sostituisce il testo dell'OCR.
    """
    candidate = [i for i, c in enumerate(caselle) if _sembra_formula_a_mano(c.testo) or not any(ch.isalpha() for ch in c.testo)]
    if not candidate:
        return caselle
    # Gruppi di pezzi vicini (union-find: ogni pezzo "punta" al capo del suo gruppo)
    capo = {i: i for i in candidate}

    def radice(i: int) -> int:
        while capo[i] != i:
            capo[i] = capo[capo[i]]
            i = capo[i]
        return i

    for posizione, i in enumerate(candidate):
        for j in candidate[posizione + 1 :]:
            if _vicine(caselle[i], caselle[j]):
                capo[radice(i)] = radice(j)
    gruppi: dict[int, list[int]] = {}
    for i in candidate:
        gruppi.setdefault(radice(i), []).append(i)
    # Un gruppo deve contenere almeno un pezzo che "sa di formula" (non solo numeri sparsi)
    validi = [g for g in gruppi.values() if any(_sembra_formula_a_mano(caselle[i].testo) for i in g)]
    if not validi:
        return caselle

    def contorno(gruppo: list[int]) -> tuple[float, float, float, float]:
        return (
            min(caselle[i].x0 for i in gruppo),
            min(caselle[i].y0 for i in gruppo),
            max(caselle[i].x1 for i in gruppo),
            max(caselle[i].y1 for i in gruppo),
        )

    try:
        letture = formule.leggi([_ritaglia(pagina, *contorno(g), margine=0.15) for g in validi])
    except formule.ModelliNonDisponibili:
        return caselle

    sostituite: set[int] = set()
    nuove: list[_Casella] = []
    for gruppo, letta in zip(validi, letture):
        if not formule.accettabile(letta, formule.SOGLIA_A_MANO):
            continue
        sostituite.update(gruppo)
        nuove.append(_Casella(*contorno(gruppo), f"${letta.latex}$", letta.sicurezza, formula=True))
    return [c for i, c in enumerate(caselle) if i not in sostituite] + nuove


def _ritaglia(pagina: Image.Image, x0: float, y0: float, x1: float, y1: float, margine: float) -> Image.Image:
    """Ritaglia un riquadro con un po' di margine (in proporzione all'altezza)."""
    bordo = margine * max(y1 - y0, 10)
    return pagina.crop(
        (
            max(0, round(x0 - bordo)),
            max(0, round(y0 - bordo)),
            min(pagina.width, round(x1 + bordo)),
            min(pagina.height, round(y1 + bordo)),
        )
    )
