"""
Divisione del testo in blocchi e riconoscimento automatico del tipo di blocco.

Un "blocco" è un pezzo di testo abbastanza piccolo da parlare di una cosa sola
(una definizione, un teorema, un esempio...). Il risolutore cercherà tra i blocchi.
"""

import re
from dataclasses import dataclass

from app.magazzino.estrazione import Paragrafo

LUNGHEZZA_IDEALE = 900  # caratteri: oltre questa soglia chiudiamo il blocco
LUNGHEZZA_MASSIMA = 1500  # un singolo paragrafo più lungo viene spezzato


@dataclass
class BloccoGrezzo:
    pagina: int | None
    testo: str
    tipo: str


# Parole che, a inizio paragrafo, indicano l'inizio di un nuovo blocco e il suo tipo.
# L'ordine conta: la prima regola che corrisponde vince.
# Negli appunti (soprattutto a mano) le intestazioni sono spesso abbreviate: "Teor", "DEF",
# "Prop.", "Cor.", "OSS/ESEMPIO"... e l'OCR può sbagliare qualche lettera ("Teoreua").
REGOLE_TIPO: list[tuple[str, str]] = [
    ("esercizio svolto", r"esercizi[oi]\s+svolt[oi]|esercizio|svolgimento|soluzione|\\begin\{(exercise|esercizio)"),
    ("teorema", r"teor\w*|thm\b|lemma|prop\.|proposizione|corol\w*|cor\.|\\begin\{(theorem|teorema|lemma)"),
    ("definizione", r"definiz\w*|def\b|\\begin\{(definition|definizione)"),
    ("esempio", r"(?:oss\w*\W{0,3})?esemp\w*|es\.(?=\s|$)|\\begin\{(example|esempio)"),
    ("metodo", r"metodo|procedimento|regola|criterio|strategia|come si (calcola|risolve)"),
]

# Simboli che possono precedere la parola chiave (numeri, cancelletti del Markdown, asterischi...)
PREFISSO = r"^[\s#*_\-\d.)(]*"

# Intestazioni che aprono sempre un blocco nuovo, anche in mezzo a un paragrafo
INTESTAZIONE_FORTE = r"(?:esercizio|teor\w*|thm\b|lemma|prop\.|proposizione|corol\w*|definiz\w*|def\b|oss\w*|esemp\w*)"


def indovina_tipo(testo: str) -> str:
    """Cerca di capire se un testo è una definizione, un teorema, ecc. guardando come inizia."""
    for tipo, schema in REGOLE_TIPO:
        if re.match(PREFISSO + "(" + schema + ")", testo, flags=re.IGNORECASE):
            return tipo
    return "altro"


def _spezza_lungo(testo: str) -> list[str]:
    """Spezza un paragrafo troppo lungo alla fine delle frasi."""
    if len(testo) <= LUNGHEZZA_MASSIMA:
        return [testo]
    pezzi: list[str] = []
    corrente = ""
    for frase in re.split(r"(?<=[.;:])\s+", testo):
        if corrente and len(corrente) + len(frase) > LUNGHEZZA_IDEALE:
            pezzi.append(corrente)
            corrente = frase
        else:
            corrente = f"{corrente} {frase}".strip()
    if corrente:
        pezzi.append(corrente)
    return pezzi


def _dividi_alle_intestazioni(paragrafo: str) -> list[str]:
    """
    Nei fogli di esercizi e negli appunti letti da foto le righe sono tutte alla stessa
    distanza: diventano un unico paragrafo, con "Esercizio 1", "Esercizio 2"... su righe
    interne. Lo dividiamo a ogni riga che inizia con un'intestazione.
    """
    pezzi: list[list[str]] = [[]]
    for riga in paragrafo.split("\n"):
        # Solo le intestazioni "forti": "Svolgimento:" o "Regola" a inizio riga continuano il blocco
        if pezzi[-1] and re.match(PREFISSO + INTESTAZIONE_FORTE, riga, flags=re.IGNORECASE):
            pezzi.append([])
        pezzi[-1].append(riga)
    return ["\n".join(righe) for righe in pezzi if "".join(righe).strip()]


def dividi_in_blocchi(paragrafi: list[Paragrafo]) -> list[BloccoGrezzo]:
    """
    Unisce i paragrafi in blocchi. Si apre un nuovo blocco quando:
    - il paragrafo (o una sua riga) inizia con una parola chiave (Definizione, Teorema, Esempio...);
    - il blocco corrente ha già raggiunto la lunghezza ideale.
    """
    blocchi: list[BloccoGrezzo] = []
    corrente: BloccoGrezzo | None = None

    for pagina, paragrafo in paragrafi:
        for pezzo in (p for parte in _dividi_alle_intestazioni(paragrafo) for p in _spezza_lungo(parte)):
            tipo = indovina_tipo(pezzo)
            inizia_nuovo = (
                corrente is None
                or tipo != "altro"
                or len(corrente.testo) + len(pezzo) > LUNGHEZZA_IDEALE
                # Una pagina nuova inizia un blocco nuovo: così ogni citazione indica la pagina giusta
                or (pagina is not None and corrente.pagina is not None and pagina != corrente.pagina)
            )
            if inizia_nuovo:
                if corrente is not None:
                    blocchi.append(corrente)
                corrente = BloccoGrezzo(pagina=pagina, testo=pezzo, tipo=tipo)
            else:
                corrente.testo += "\n\n" + pezzo

    if corrente is not None:
        blocchi.append(corrente)
    return blocchi
