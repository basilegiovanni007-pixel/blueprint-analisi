"""
Lettura delle formule nelle immagini (foto, scansioni, pagine di PDF).

L'OCR normale (ocr.py) legge le righe di testo una alla volta: per questo non capisce le
formule "su due piani", come le frazioni, le radici e gli esponenti. Qui usiamo due modelli
fatti apposta per la matematica, del progetto Pix2Text (licenza MIT), che girano sul
computer con onnxruntime, senza internet:

1. un modello che TROVA le formule nella pagina (MFD, "Mathematical Formula Detection"):
   restituisce dei riquadri, distinguendo le formule in mezzo al testo da quelle su una riga
   a sé. Funziona molto bene sui documenti stampati, poco sulla scrittura a mano;
2. un modello che LEGGE una formula ritagliata e la scrive in LaTeX (MFR, "Recognition"):
   "1 su radice di 1 meno x quadro" disegnata diventa \\frac{1}{\\sqrt{1-x^{2}}}.
   Riconosce anche molte formule scritte a mano.

Il modello che legge lavora a "passi": scrive un pezzo di LaTeX alla volta, ogni volta
scegliendo il pezzo più probabile. La probabilità media di quei pezzi ci dice quanto è
sicuro: le letture incerte le scartiamo e teniamo il testo letto dall'OCR normale.
"""

import json
import logging
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from app import config

LATO_MFR = 384  # il modello che legge vuole immagini 384x384
LATO_MFD = 768  # quello che trova le formule lavora su 768x768
SOGLIA_TROVATA = 0.45  # sicurezza minima per considerare un riquadro una formula
MASSIMO_PEZZI = 400  # lunghezza massima di una formula letta (in pezzi di LaTeX)
GRUPPO = 6  # quante formule leggere insieme (più veloce che una alla volta)

# Sicurezza minima di una formula letta per preferirla al testo letto in altro modo.
# Con la scrittura a mano serve più cautela: le letture sbagliate hanno sicurezza più bassa
# (nelle prove su una lezione vera: quelle giuste sopra 0,92, quelle sbagliate quasi tutte sotto 0,87).
SOGLIA_STAMPATO = 0.75
SOGLIA_A_MANO = 0.9

log = logging.getLogger(__name__)


@dataclass
class Riquadro:
    x0: float
    y0: float
    x1: float
    y1: float
    sicurezza: float
    isolata: bool  # True = formula su una riga a sé; False = formula in mezzo al testo

    @property
    def area(self) -> float:
        return max(0.0, self.x1 - self.x0) * max(0.0, self.y1 - self.y0)


@dataclass
class FormulaLetta:
    latex: str
    sicurezza: float  # probabilità media dei pezzi scelti, da 0 a 1


class ModelliNonDisponibili(Exception):
    """I modelli delle formule non ci sono (installazione incompleta): si usa solo l'OCR normale."""


class _Modelli:
    """Carica i modelli una volta sola, la prima volta che servono."""

    def __init__(self) -> None:
        self._lucchetto = threading.Lock()
        self.encoder = self.decoder = self.rilevatore = self.tokenizer = None
        self.inizio = self.fine = 0

    def prepara(self) -> "_Modelli":
        with self._lucchetto:
            if self.encoder is not None:
                return self
            cartella = config.CARTELLA_MODELLI_FORMULE
            file = {
                "encoder": cartella / "mfr-encoder_model.onnx",
                "decoder": cartella / "mfr-decoder_model.onnx",
                "tokenizer": cartella / "mfr-tokenizer.json",
                "rilevatore": cartella / "mfd-v20240618.onnx",
            }
            if not all(p.exists() for p in file.values()):
                raise ModelliNonDisponibili(f"Mancano i modelli per leggere le formule in {cartella}.")
            import onnxruntime as ort
            from tokenizers import Tokenizer

            opzioni = ort.SessionOptions()
            opzioni.log_severity_level = 3  # niente messaggi tecnici
            fornitori = ["CPUExecutionProvider"]
            self.encoder = ort.InferenceSession(str(file["encoder"]), opzioni, providers=fornitori)
            self.decoder = ort.InferenceSession(str(file["decoder"]), opzioni, providers=fornitori)
            self.rilevatore = ort.InferenceSession(str(file["rilevatore"]), opzioni, providers=fornitori)
            self.tokenizer = Tokenizer.from_file(str(file["tokenizer"]))
            generazione = cartella / "mfr-generation_config.json"
            impostazioni = json.loads(generazione.read_text(encoding="utf-8")) if generazione.exists() else {}
            self.inizio = int(impostazioni.get("decoder_start_token_id", 1))
            self.fine = int(impostazioni.get("eos_token_id", 2))
            return self


_modelli = _Modelli()


def disponibili() -> bool:
    """True se i modelli delle formule sono presenti (nel programma installato lo sono sempre)."""
    try:
        _modelli.prepara()
        return True
    except ModelliNonDisponibili:
        return False
    except Exception as errore:  # pragma: no cover - modelli rovinati: si va avanti senza
        log.warning("Modelli delle formule non utilizzabili: %s", errore)
        return False


# ---------- trovare le formule ----------


def trova(immagine: Image.Image, soglia: float = SOGLIA_TROVATA) -> list[Riquadro]:
    """Trova le formule in una pagina. Restituisce i riquadri in pixel dell'immagine."""
    modelli = _modelli.prepara()
    immagine = immagine.convert("RGB")
    larghezza, altezza = immagine.size
    scala = LATO_MFD / max(larghezza, altezza)
    tela = Image.new("RGB", (LATO_MFD, LATO_MFD), (114, 114, 114))
    tela.paste(immagine.resize((round(larghezza * scala), round(altezza * scala)), Image.BILINEAR), (0, 0))
    dati = np.asarray(tela, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    uscita = modelli.rilevatore.run(None, {"images": dati})[0][0].T  # una riga per riquadro candidato
    punteggi = uscita[:, 4:]
    migliori = punteggi.max(axis=1)
    candidati = []
    for (cx, cy, w, h), sicurezza, classe in zip(uscita[:, :4], migliori, punteggi.argmax(axis=1)):
        if sicurezza < soglia:
            continue
        candidati.append(
            Riquadro(
                x0=max(0.0, (cx - w / 2) / scala),
                y0=max(0.0, (cy - h / 2) / scala),
                x1=min(larghezza, (cx + w / 2) / scala),
                y1=min(altezza, (cy + h / 2) / scala),
                sicurezza=float(sicurezza),
                isolata=bool(classe == 1),
            )
        )
    # Lo stesso oggetto viene trovato più volte con riquadri quasi uguali: teniamo il più sicuro
    candidati.sort(key=lambda r: -r.sicurezza)
    scelti: list[Riquadro] = []
    for riquadro in candidati:
        if all(sovrapposizione(riquadro, altro) < 0.5 for altro in scelti):
            scelti.append(riquadro)
    return sorted(scelti, key=lambda r: (r.y0, r.x0))


def sovrapposizione(a: Riquadro, b: Riquadro) -> float:
    """Quanta parte del riquadro più piccolo è coperta dall'altro (da 0 a 1)."""
    larghezza = min(a.x1, b.x1) - max(a.x0, b.x0)
    altezza = min(a.y1, b.y1) - max(a.y0, b.y0)
    if larghezza <= 0 or altezza <= 0:
        return 0.0
    return larghezza * altezza / max(1e-9, min(a.area, b.area))


# ---------- leggere le formule ----------


def _prepara_ritaglio(ritaglio: Image.Image) -> np.ndarray:
    # Un po' di margine bianco attorno aiuta il modello, come nelle immagini su cui ha imparato
    ritaglio = ImageOps.expand(ritaglio.convert("RGB"), border=max(4, round(0.08 * min(ritaglio.size))), fill="white")
    ritaglio = ritaglio.resize((LATO_MFR, LATO_MFR), Image.BICUBIC)
    return (np.asarray(ritaglio, dtype=np.float32) / 127.5 - 1.0).transpose(2, 0, 1)


def leggi(ritagli: list[Image.Image]) -> list[FormulaLetta]:
    """Legge una o più formule (immagini già ritagliate) e le restituisce in LaTeX."""
    risultati: list[FormulaLetta] = []
    for inizio in range(0, len(ritagli), GRUPPO):
        risultati.extend(_leggi_gruppo(ritagli[inizio : inizio + GRUPPO]))
    return risultati


def _leggi_gruppo(ritagli: list[Image.Image]) -> list[FormulaLetta]:
    modelli = _modelli.prepara()
    immagini = np.stack([_prepara_ritaglio(r) for r in ritagli])
    stati = modelli.encoder.run(None, {"pixel_values": immagini})[0]
    quanti = len(ritagli)
    pezzi = np.full((quanti, 1), modelli.inizio, dtype=np.int64)
    finite = np.zeros(quanti, dtype=bool)
    probabilita: list[list[float]] = [[] for _ in range(quanti)]
    for _ in range(MASSIMO_PEZZI):
        logits = modelli.decoder.run(None, {"input_ids": pezzi, "encoder_hidden_states": stati})[0][:, -1, :]
        # softmax: da punteggi a probabilità, per sapere quanto è sicura ogni scelta
        esponenziali = np.exp(logits - logits.max(axis=1, keepdims=True))
        probabili = esponenziali / esponenziali.sum(axis=1, keepdims=True)
        prossimi = probabili.argmax(axis=1)
        for i in range(quanti):
            if not finite[i]:
                probabilita[i].append(float(probabili[i, prossimi[i]]))
        prossimi = np.where(finite, 0, prossimi)  # chi ha finito aggiunge solo "riempitivo"
        finite |= prossimi == modelli.fine
        pezzi = np.concatenate([pezzi, prossimi[:, None]], axis=1)
        if finite.all():
            break
    risultati = []
    for i in range(quanti):
        sequenza = [int(p) for p in pezzi[i, 1:] if p not in (modelli.fine, 0)]
        latex = modelli.tokenizer.decode(sequenza, skip_special_tokens=True)
        sicurezza = float(np.mean(probabilita[i])) if probabilita[i] else 0.0
        risultati.append(FormulaLetta(pulisci_latex(latex), round(sicurezza, 3)))
    return risultati


def pulisci_latex(latex: str) -> str:
    """
    Il modello scrive il LaTeX con uno spazio tra ogni pezzo ("\\frac { 1 } { x }"):
    lo compattiamo, così si legge meglio e si cerca meglio nel Magazzino.
    """
    import re

    latex = latex.strip()
    # Una riga sola chiusa in una "tabella" (\begin{array}{c}{{...}}\end{array}): togliamo la tabella
    if m := re.fullmatch(r"\\begin\s*\{\s*array\s*\}\s*\{[lcr\s|]*\}\s*(.*?)\s*(?:\\\\\s*)?\\end\s*\{\s*array\s*\}", latex, re.S):
        interno = m.group(1).strip()
        if "\\\\" not in interno:
            latex = re.sub(r"^\{\s*\{(.*)\}\s*\}$", r"\1", interno, flags=re.S)
            latex = re.sub(r"\}\s*&\s*\{", " ", latex).replace("&", " ")
    # Comandi di stile che non cambiano il significato
    latex = re.sub(r"\\(?:boldmath|unboldmath|displaystyle|textstyle|scriptstyle|limits|nolimits|bf|rm|it|sf)(?![A-Za-z])", " ", latex)

    def parola(m: re.Match) -> str:
        """\\operatorname{l i m} -> \\lim ; \\mathrm{d} -> d ; \\mathrm{e n} -> \\mathrm{en} (parole vere restano)."""
        unita = "".join(m.group(1).split())
        if unita in _FUNZIONI_LATEX:
            return f"\\{unita} "
        return unita if len(unita) <= 2 else f"\\mathrm{{{unita}}}"

    latex = re.sub(r"\\(?:operatorname\*?|mathrm|mathit|mathnormal)\s*\{\s*((?:[A-Za-z]\s*)+)\}", parola, latex)
    # \mathrm{...} con dentro altro (simboli, comandi): conta solo il contenuto
    while (nuovo := re.sub(r"\\(?:mathrm|mathit)\s*\{([^{}]*[^A-Za-z\s{}][^{}]*)\}", r"\1", latex)) != latex:
        latex = nuovo
    # \underset{x\to0}{\lim} -> \lim_{x\to0}
    latex = re.sub(r"\\underset\s*\{([^{}]*)\}\s*\{\s*([^{}]*?)\s*\}", r"\2_{\1}", latex)
    latex = re.sub(r"\\overset\s*\{([^{}]*)\}\s*\{\s*([^{}]*?)\s*\}", r"\2^{\1}", latex)
    # La barra della radice letta come \overline: \sqrt{\overline{1+x}} -> \sqrt{1+x}
    latex = re.sub(r"(\\sqrt\s*(?:\[[^\]]*\])?\s*\{)\s*\\overline\s*", r"\1", latex)
    # Graffe doppie inutili: \sqrt{{1+x}} -> \sqrt{1+x}
    while (nuovo := re.sub(r"\{\s*\{([^{}]*)\}\s*\}", r"{\1}", latex)) != latex:
        latex = nuovo
    # {\int_{0}}^{1} -> \int_{0}^{1}
    latex = re.sub(r"\{\s*(\\(?:int|iint|oint|sum|prod))\s*_\s*(\{[^{}]*\}|\S)\s*\}\s*\^", r"\1_\2^", latex)
    # Gli spazi "tipografici" (\; \, \quad...) non servono a capire la formula
    latex = re.sub(r"\\(?:[;,:!>]|quad|qquad)|\\ (?=\s*[\\=+\-(])|~", " ", latex)

    def lettere(m: re.Match) -> str:
        """Lettere staccate ("s i n x", "d x"): le riuniamo, riconoscendo i nomi delle funzioni."""
        unita = m.group(0).replace(" ", "")
        for nome in sorted(_FUNZIONI_LATEX, key=len, reverse=True):
            if unita.startswith(nome) and len(unita) - len(nome) <= 2:
                resto = unita[len(nome) :]
                return f"\\{nome} {resto}".rstrip() + " "
        return unita

    latex = re.sub(r"(?<![\\A-Za-z])(?:[A-Za-z] ){1,6}[A-Za-z]+", lettere, latex)
    latex = re.sub(r"\s*([{}^_()\[\]=+,])\s*", r"\1", latex)
    latex = re.sub(r"\s{2,}", " ", latex)
    # Punteggiatura della frase finita nel riquadro (": \lim..." oppure "... dx .")
    return latex.strip().strip(":;,.").strip()


_FUNZIONI_LATEX = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "ln", "log", "exp", "lim", "max", "min", "sup", "inf", "det",
}  # fmt: skip


# ---------- è davvero una formula? ----------


def sembra_formula(latex: str) -> bool:
    """
    Una lettura "da formula" contiene struttura matematica (frazioni, radici, esponenti,
    uguaglianze, simboli). Se invece è fatta quasi solo di parole in \\mathrm o \\text,
    il modello ha letto del testo normale: meglio tenere la lettura dell'OCR.
    """
    import re

    if not latex or len(latex) < 2:
        return False
    parole = re.findall(r"\\(?:mathrm|text|textbf|mathbf|operatorname)\{([^{}]*)\}", latex)
    lettere_parole = sum(len(re.sub(r"[^A-Za-z]", "", p)) for p in parole)
    strutture = len(re.findall(r"\\frac|\\sqrt|\\int|\\sum|\\lim|\\prod|\^|_|=|\\in|\\forall|\\leq|\\geq|\\neq|\\to|\\infty|[+\-<>]", latex))
    if lettere_parole > 12 and lettere_parole > 3 * strutture:
        return False
    return strutture > 0 or bool(re.search(r"\\[A-Za-z]+", latex))


def ha_difetti(latex: str) -> bool:
    """
    Segni tipici di una lettura sbagliata (soprattutto con la scrittura a mano):
    - caratteri "strani" (\\mathfrak, \\mathtt, \\underline...): il modello non ha capito le lettere;
    - più righe una sotto l'altra (\\begin{array} con \\\\): ha preso pezzi di righe diverse;
    - lo stesso pezzo ripetuto molte volte di fila ("tin tin tin tin"): si è "inceppato".
    """
    import re

    if re.search(r"\\(?:mathfrak|mathtt|mathsf|underline|underbar|underbrace|overbrace|mathbb\{[a-z])", latex):
        return True
    if re.search(r"\\begin\s*\{\s*(?:array|matrix|pmatrix|aligned|cases)\s*\}", latex) and "\\\\" in latex:
        return True
    if len(re.findall(r"\\mathbf|\\boldsymbol|\\bf\b", latex)) >= 2:
        return True
    pezzi = re.findall(r"\\[A-Za-z]+|[A-Za-z]+|\S", latex)
    for lunghezza in (1, 2, 3):
        for i in range(len(pezzi) - 5 * lunghezza):
            blocco = pezzi[i : i + lunghezza]
            if all(pezzi[i + k * lunghezza : i + (k + 1) * lunghezza] == blocco for k in range(1, 5)) and any(
                len(p) > 1 for p in blocco
            ):
                return True
    return False


def simbolo_isolato(latex: str) -> bool:
    r"""Un solo simbolo strano (\clubsuit, \aleph...) è quasi sempre una macchia letta come formula."""
    import re

    return bool(re.fullmatch(r"\\[A-Za-z]+(?:\{[^{}]*\})?|[^A-Za-z0-9]", latex.strip()))


def accettabile(letta: FormulaLetta, soglia: float = SOGLIA_STAMPATO) -> bool:
    """Teniamo una formula letta solo se il modello è sicuro e il risultato è davvero matematica."""
    return (
        letta.sicurezza >= soglia
        and sembra_formula(letta.latex)
        and not ha_difetti(letta.latex)
        and not simbolo_isolato(letta.latex)
    )
