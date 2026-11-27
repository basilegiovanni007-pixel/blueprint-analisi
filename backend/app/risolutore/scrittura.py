"""
Dalla scrittura matematica "come capita" alla scrittura "da calcolatrice".

Gli studenti (e i file da cui leggiamo gli esercizi) scrivono le formule in mille modi:
- LaTeX:        \\frac{1}{\\sqrt{x}},  \\frac12,  {x \\over 2},  \\sin^2 x,  \\log_{2} x
- simboli:      x², e⁻ˣ, ½, √x, ∛(x+1), log₂x, 2·x, x−1, θ
- a parole:     "radice di x", "x al quadrato", "1 fratto x"
- abbreviate:   sin x cos x,  sen²x,  sh x,  tg⁻¹ x,  2πx,  0,5x

Qui le portiamo tutte alla stessa forma, con parentesi e segni espliciti, ad esempio
"sin x cos x" -> "sin(x)*cos(x)" e "√x²+1" -> "sqrt(x^(2))+1". Poi SymPy la legge
(vedi leggi_espressione in interpreta.py).

Le regole scelte per i casi ambigui (sono le stesse delle calcolatrici scientifiche):
- una funzione senza parentesi prende il "termine" che segue, fino a +, -, *, / o a
  un'altra funzione: "sin 2x" è sin(2x), "sin x cos x" è sin(x)·cos(x), "ln x + 1" è ln(x)+1;
- la radice senza parentesi prende solo ciò che segue subito, con il suo esponente:
  "√2x" è √2·x, "√x²+1" è √(x²)+1. Per tutto il resto servono le parentesi: √(x²+1);
- l'esponente senza parentesi è solo ciò che segue subito: "e^2x" è e²·x, "e^(2x)" è e^(2x).
"""

import re
import unicodedata

from app.risolutore.modelli import ErroreRisolutore

# ---------- nomi riconosciuti ----------

# Funzioni: nome scritto dallo studente -> nome usato nei calcoli
FUNZIONI: dict[str, str] = {
    "sin": "sin", "sen": "sin", "cos": "cos", "tan": "tan", "tg": "tan",
    "cot": "cot", "cotg": "cot", "ctg": "cot", "sec": "sec", "csc": "csc", "cosec": "csc",
    "arcsin": "asin", "arcsen": "asin", "asin": "asin", "arccos": "acos", "acos": "acos",
    "arctan": "atan", "arctg": "atan", "atan": "atan", "arccot": "acot", "arccotg": "acot", "acot": "acot",
    "sinh": "sinh", "senh": "sinh", "sh": "sinh", "cosh": "cosh", "ch": "cosh",
    "tanh": "tanh", "tgh": "tanh", "th": "tanh",
    "arcsinh": "asinh", "asinh": "asinh", "settsh": "asinh", "arccosh": "acosh", "acosh": "acosh", "settch": "acosh",
    "arctanh": "atanh", "atanh": "atanh", "settth": "atanh",
    "ln": "log", "log": "log", "exp": "exp", "abs": "abs", "sgn": "sign", "sign": "sign",
    "sqrt": "sqrt", "radq": "sqrt", "cbrt": "cbrt",
}  # fmt: skip

# Queste prendono come argomento solo ciò che segue subito (come il simbolo √)
RADICI = {"sqrt", "cbrt"}

# f^-1 per le funzioni trigonometriche e iperboliche è la funzione inversa (sin⁻¹ x = arcsin x)
INVERSE = {"sin": "asin", "cos": "acos", "tan": "atan", "cot": "acot", "sinh": "asinh", "cosh": "acosh", "tanh": "atanh"}

COSTANTI = {"pi": "pi", "oo": "oo", "e": "e"}

# Lettere greche usate come variabili (θ nelle coordinate polari, α e β come angoli...).
# "lambda" in Python è una parola riservata: SymPy la chiama "lamda".
GRECHE: dict[str, str] = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
    "varepsilon": "epsilon", "zeta": "zeta", "eta": "eta", "theta": "theta", "vartheta": "theta",
    "iota": "iota", "kappa": "kappa", "lambda": "lamda", "lamda": "lamda", "mu": "mu", "nu": "nu",
    "xi": "xi", "rho": "rho", "sigma": "sigma", "tau": "tau", "phi": "phi", "varphi": "phi",
    "chi": "chi", "psi": "psi", "omega": "omega",
}  # fmt: skip

SIMBOLI_GRECI = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ϵ": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ϑ": "theta", "ι": "iota", "κ": "kappa", "λ": "lamda", "μ": "mu", "ν": "nu",
    "ξ": "xi", "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi", "ϕ": "phi", "χ": "chi", "ψ": "psi",
    "ω": "omega", "π": "pi",
}  # fmt: skip


# ---------- 1. LaTeX ----------


def _gruppo(testo: str, inizio: int) -> tuple[str, int]:
    """Dato l'indice di una graffa aperta, restituisce il contenuto fino alla graffa che la chiude."""
    livello = 0
    for i in range(inizio, len(testo)):
        if testo[i] == "{":
            livello += 1
        elif testo[i] == "}":
            livello -= 1
            if livello == 0:
                return testo[inizio + 1 : i], i + 1
    raise ErroreRisolutore("Nel LaTeX c'è una parentesi graffa che non si chiude.")


def _argomento(testo: str, posizione: int) -> tuple[str, int]:
    """
    Legge un argomento LaTeX: {gruppo}, un comando (\\pi) o un solo carattere.
    Così si capiscono anche le scritture abbreviate come \\frac12 o \\sqrt x.
    """
    while posizione < len(testo) and testo[posizione] == " ":
        posizione += 1
    if posizione >= len(testo):
        raise ErroreRisolutore("Nel LaTeX manca un argomento (ad esempio il denominatore di \\frac).")
    if testo[posizione] == "{":
        return _gruppo(testo, posizione)
    if m := re.match(r"\\[A-Za-z]+", testo[posizione:]):
        return m.group(0), posizione + m.end()
    return testo[posizione], posizione + 1


def _sostituisci_comando(testo: str, comando: str, quanti: int, costruisci) -> str:
    """Sostituisce \\comando{a}{b}... (o \\comando ab) con ciò che restituisce "costruisci"."""
    schema = re.compile(re.escape(comando) + r"(?![A-Za-z])")
    while m := schema.search(testo):
        argomenti, fine = [], m.end()
        for _ in range(quanti):
            argomento, fine = _argomento(testo, fine)
            argomenti.append(argomento)
        testo = testo[: m.start()] + costruisci(*argomenti) + testo[fine:]
    return testo


def _sostituisci_over(testo: str) -> str:
    """{a \\over b} -> ((a)/(b)): la frazione alla "TeX" vale per tutto il gruppo in cui si trova."""
    while (posizione := testo.find("\\over")) != -1:
        sinistra = posizione
        livello = 0
        while sinistra > 0:
            sinistra -= 1
            if testo[sinistra] == "}":
                livello += 1
            elif testo[sinistra] == "{":
                if livello == 0:
                    break
                livello -= 1
        else:
            sinistra = -1
        destra, livello = posizione + len("\\over"), 0
        while destra < len(testo):
            if testo[destra] == "{":
                livello += 1
            elif testo[destra] == "}":
                if livello == 0:
                    break
                livello -= 1
            destra += 1
        numeratore = testo[sinistra + 1 : posizione]
        denominatore = testo[posizione + len("\\over") : destra]
        testo = testo[: max(sinistra, 0)] + f"(({numeratore})/({denominatore}))" + testo[destra + 1 :]
    return testo


ORDINI_DERIVATA = {"2": "seconda", "3": "terza", "4": "quarta"}

NOMI_LATEX = (
    "arcsin|arccos|arctan|arctg|arcsen|arccot|sinh|cosh|tanh|sin|sen|cos|tan|tg|cot|cotg|sec|csc|"
    "sh|ch|th|ln|log|exp|lim|int|iint|iiint|oint|sum|max|min|sup|inf|det"
)


def latex_in_testo(testo: str) -> str:
    """Converte i comandi LaTeX nella scrittura "da calcolatrice" (lascia intatto il resto della frase)."""
    if "\\" not in testo and "{" not in testo:
        return testo
    testo = testo.replace("$", " ")
    # Delimitatori e comandi che non cambiano il significato: dimensioni, spazi, stile
    testo = re.sub(r"\\(?:left|right|[bB]igg?[lrm]?)(?![A-Za-z])", "", testo)
    testo = re.sub(r"\\(?:displaystyle|textstyle|scriptstyle|limits|nolimits|quad|qquad)(?![A-Za-z])|\\[,;:! ]|~", " ", testo)
    testo = re.sub(r"\\[\[\]()]", " ", testo)  # \( \) \[ \] delimitano le formule
    testo = testo.replace("\\{", "(").replace("\\}", ")").replace("\\|", "|")
    # Apici di derivata: y^{\prime\prime} e y^\prime -> y'' e y'
    testo = re.sub(r"\^\s*\{\s*((?:\\prime\s*)+)\}", lambda m: "'" * m.group(1).count("prime"), testo)
    testo = re.sub(r"\^\s*\\prime(?![A-Za-z])", "'", testo)
    # Comandi di formato: conta solo il contenuto (\mathrm{e} -> e, \operatorname{arctg} -> arctg)
    testo = _sostituisci_comando(
        testo,
        r"\mathrm",
        1,
        lambda a: f" {a} ",
    )
    for comando in (r"\operatorname", r"\text", r"\textrm", r"\textit", r"\mathit", r"\mathbf", r"\boldsymbol", r"\mathsf", r"\mbox", r"\mathnormal"):
        testo = _sostituisci_comando(testo, comando, 1, lambda a: f" {a} ")
    # Strutture con argomenti: frazioni e radici (anche \frac12 e \sqrt x)
    testo = re.sub(r"\\[dtc]frac(?![A-Za-z])", r"\\frac", testo)
    # \frac{d}{dx} e \frac{d^2}{dx^2} sono il simbolo di derivata, non una frazione
    testo = re.sub(r"\\frac\s*\{\s*d\s*\}\s*\{\s*d\s*([a-z])\s*\}", r" d/d\1 ", testo)
    testo = re.sub(
        r"\\frac\s*\{\s*d\s*\^\s*\{?\s*([234])\s*\}?\s*\}\s*\{\s*d\s*([a-z])\s*\^\s*\{?\s*[234]\s*\}?\s*\}",
        lambda m: f" derivata {ORDINI_DERIVATA[m.group(1)]} d/d{m.group(2)} ",
        testo,
    )
    testo = re.sub(r"\\sqrt\s*\[([^\]]+)\]", r"\\radice{\1}", testo)  # radice n-esima
    testo = _sostituisci_comando(testo, "\\frac", 2, lambda a, b: f"(({a})/({b}))")
    testo = _sostituisci_comando(testo, "\\radice", 2, lambda n, a: f"(({a})^(1/({n})))")
    testo = _sostituisci_comando(testo, "\\sqrt", 1, lambda a: f"sqrt({a})")
    testo = _sostituisci_over(testo)
    # Simboli
    for comando, sostituto in (
        ("cdot", "*"), ("times", "*"), ("ast", "*"), ("div", "/"), ("infty", "oo"), ("pm", "±"), ("mp", "∓"),
        ("to", "->"), ("rightarrow", "->"), ("longrightarrow", "->"), ("mapsto", "->"),
        ("geq", ">="), ("ge", ">="), ("leq", "<="), ("le", "<="), ("neq", "!="), ("ne", "!="),
        ("lvert", "|"), ("rvert", "|"), ("vert", "|"), ("mid", "|"), ("lbrace", "("), ("rbrace", ")"),
        ("prime", "'"), ("cdots", " "), ("ldots", " "), ("dots", " "),
        ("sum", " serie "), ("iint", " integrale doppio di "), ("nabla", " gradiente di "),
    ):  # fmt: skip
        testo = re.sub(rf"\\{comando}(?![A-Za-z])", lambda _m, s=sostituto: f" {s} ", testo)
    testo = re.sub(rf"\\({NOMI_LATEX}|pi)(?![A-Za-z])", r" \1 ", testo)
    testo = re.sub(r"\\([A-Za-z]+)", lambda m: f" {m.group(1)} " if m.group(1) in GRECHE else " ", testo)
    # Le graffe rimaste (es. in x^{2}) diventano parentesi tonde
    return testo.replace("{", "(").replace("}", ")")


# ---------- 2. Simboli Unicode ----------

APICI = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷᶻ", "0123456789+-=()nixyabcdefghjklmoprstuvwz"))
PEDICI = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₙᵢⱼₖₘₚₜ", "0123456789+-=()aeoxnijkmpt"))
FRAZIONI = {
    "½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅖": "2/5", "⅗": "3/5",
    "⅘": "4/5", "⅙": "1/6", "⅚": "5/6", "⅐": "1/7", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
    "⅑": "1/9", "⅒": "1/10",
}  # fmt: skip
OPERATORI = {
    "−": "-", "–": "-", "—": "-", "‐": "-", "‑": "-", "﹣": "-", "－": "-", "＋": "+",
    "·": "*", "⋅": "*", "•": "*", "∙": "*", "×": "*", "✕": "*", "∗": "*",
    "÷": "/", "⁄": "/", "∕": "/", "ℯ": "e", "∞": "oo", "\u00a0": " ", "\u2009": " ", "\u202f": " ",
}  # fmt: skip


def normalizza_simboli(testo: str) -> str:
    """Esponenti e indici scritti in piccolo, frazioni come ½, segni tipografici, lettere greche."""
    testo = re.sub(f"[{''.join(APICI)}]+", lambda m: "^(" + "".join(APICI[c] for c in m.group(0)) + ")", testo)
    testo = re.sub(f"[{''.join(PEDICI)}]+", lambda m: "_(" + "".join(PEDICI[c] for c in m.group(0)) + ")", testo)
    testo = re.sub(f"[{''.join(FRAZIONI)}]", lambda m: f"({FRAZIONI[m.group(0)]})", testo)
    for simbolo, sostituto in OPERATORI.items():
        testo = testo.replace(simbolo, sostituto)
    testo = re.sub(f"[{''.join(SIMBOLI_GRECI)}]", lambda m: f" {SIMBOLI_GRECI[m.group(0)]} ", testo)
    return testo


# ---------- 3. Formule a parole ----------

PAROLE = [
    (r"\bradice\s+quadrata\s+(?:di\s+)?", "√"), (r"\bradice\s+cubica\s+(?:di\s+)?", "∛"), (r"\bradice\s+(?:di\s+)?", "√"),
    (r"\bal\s+quadrato\b", "^2"), (r"\bal\s+cubo\b", "^3"),
    (r"\balla\s+seconda\b", "^2"), (r"\balla\s+terza\b", "^3"), (r"\balla\s+quarta\b", "^4"), (r"\balla\s+quinta\b", "^5"),
    (r"\balla\s+meno\s+", "^-"), (r"\balla\s+", "^"), (r"\belevat[oa]\s+(?:al?l?a?\s+)?", "^"),
    (r"\b(?:fratto|diviso)\b", "/"), (r"\bper\b", "*"), (r"\bpi[uù]\b", "+"), (r"\bmeno\b", "-"),
    (r"\bpi\s+greco\b", "pi"), (r"\bvalore\s+assoluto\s+di\b", "abs"),
    (r"\blogaritmo\s+(?:naturale\s+)?di\b", "ln"), (r"\besponenziale\s+di\b", "exp"),
    (r"\bseno\s+iperbolico\s+di\b", "sinh"), (r"\bcoseno\s+iperbolico\s+di\b", "cosh"),
    (r"\barcoseno\s+di\b", "arcsin"), (r"\barcocoseno\s+di\b", "arccos"), (r"\barcotangente\s+di\b", "arctan"),
    (r"\bseno\s+di\b", "sin"), (r"\bcoseno\s+di\b", "cos"), (r"\btangente\s+di\b", "tan"),
]  # fmt: skip


def parole_in_simboli(testo: str) -> str:
    for schema, sostituto in PAROLE:
        testo = re.sub(schema, sostituto, testo, flags=re.IGNORECASE)
    return testo


# ---------- 4. Funzioni, radici e prodotti sottintesi ----------

_PEZZO = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|([A-Za-z]+)|(\*\*|[-+*/^(),!_√∛∜])|(\S))")


def _pezzi(testo: str) -> list[tuple[str, str]]:
    """Divide la formula in pezzi: ("num", "2"), ("nome", "x"), ("funz", "sin"), ("op", "+")..."""
    pezzi: list[tuple[str, str]] = []
    posizione = 0
    while posizione < len(testo):
        m = _PEZZO.match(testo, posizione)
        if not m or m.end() == posizione:
            break
        numero, nome, operatore, altro = m.groups()
        posizione = m.end()
        if numero:
            pezzi.append(("num", numero))
        elif nome:
            # "x2": lettera subito seguita da cifre. È ambiguo (x² o 2x?): chiediamo di scriverlo meglio
            if posizione < len(testo) and testo[posizione].isdigit() and nome.lower() not in FUNZIONI:
                cifre = re.match(r"\d+", testo[posizione:]).group(0)
                raise ErroreRisolutore(
                    f'Non capisco "{nome}{cifre}": scrivi {nome}^{cifre} per la potenza oppure {cifre}{nome} per il prodotto.'
                )
            pezzi.extend(_dividi_nome(nome))
        elif operatore:
            pezzi.append(("op", "^" if operatore == "**" else operatore))
        else:
            pezzi.append(("altro", altro))
    return pezzi


def _dividi_nome(nome: str) -> list[tuple[str, str]]:
    """
    Riconosce un nome: una funzione (sin), una costante (pi), una lettera greca (theta),
    oppure più cose scritte attaccate: "xsinx" -> x·sin x, "2pix" -> pi·x, "xy" -> x·y.
    """
    basso = nome.lower()
    if basso in FUNZIONI:
        return [("funz", FUNZIONI[basso])]
    if basso in GRECHE:
        return [("nome", GRECHE[basso])]
    if len(nome) == 1:
        return [("nome", "e" if nome == "e" else nome)]
    if basso in COSTANTI:
        return [("nome", COSTANTI[basso])]
    # Più nomi attaccati: a ogni passo prendiamo il nome conosciuto più lungo, altrimenti una lettera
    conosciuti = {**{n: ("funz", f) for n, f in FUNZIONI.items()}, "pi": ("nome", "pi"), "oo": ("nome", "oo")}
    risultato, lettere, i = [], 0, 0
    while i < len(nome):
        trovato = next(
            (n for n in sorted(conosciuti, key=len, reverse=True) if len(n) > 1 and basso.startswith(n, i)),
            None,
        )
        if trovato:
            risultato.append(conosciuti[trovato])
            i += len(trovato)
        else:
            risultato.append(("nome", nome[i]))
            lettere += 1
            i += 1
    if lettere > 3:
        raise ErroreRisolutore(
            f'Non riconosco "{nome}" nella formula. Se è un prodotto, metti il segno *: ad esempio x*sin(x) invece di xsin(x).'
        )
    return risultato


class _Lettore:
    """Rilegge i pezzi della formula aggiungendo parentesi e segni sottintesi."""

    def __init__(self, pezzi: list[tuple[str, str]]) -> None:
        self.pezzi = pezzi
        self.i = 0

    def guarda(self, avanti: int = 0) -> tuple[str, str] | None:
        posizione = self.i + avanti
        return self.pezzi[posizione] if posizione < len(self.pezzi) else None

    def prendi(self) -> tuple[str, str]:
        pezzo = self.pezzi[self.i]
        self.i += 1
        return pezzo

    def _inizia_fattore(self, pezzo: tuple[str, str] | None, anche_funzioni: bool = True) -> bool:
        if pezzo is None:
            return False
        tipo, valore = pezzo
        if tipo in ("num", "nome") or (tipo == "op" and valore == "("):
            return True
        return anche_funzioni and (tipo == "funz" or (tipo == "op" and valore in "√∛∜"))

    def espressione(self, chiusura: str | None = None) -> str:
        """Una sequenza di fattori e operatori, fino alla parentesi che chiude (o alla fine)."""
        uscita: list[str] = []
        precedente_fattore = False
        while (pezzo := self.guarda()) is not None:
            tipo, valore = pezzo
            if tipo == "op" and valore == ")":
                if chiusura == ")":
                    break
                raise ErroreRisolutore("Nella formula c'è una parentesi chiusa di troppo.")
            if self._inizia_fattore(pezzo):
                if precedente_fattore:
                    uscita.append("*")  # prodotto sottinteso: 2x, x(x+1), sin(x)cos(x)
                uscita.append(self.fattore())
                precedente_fattore = True
            else:
                self.prendi()
                uscita.append(valore)
                precedente_fattore = tipo == "op" and valore == "!"
        return "".join(uscita)

    def _gruppo(self) -> str:
        """Legge (…) e restituisce il contenuto riletto."""
        self.prendi()  # "("
        interno = self.espressione(chiusura=")")
        if self.guarda() is None:
            raise ErroreRisolutore("Nella formula c'è una parentesi aperta che non si chiude.")
        self.prendi()  # ")"
        return interno

    def _esponente(self) -> str:
        """Ciò che segue ^: un gruppo (…), oppure un solo fattore con il segno (x^-1, e^-x, e^sin x)."""
        pezzo = self.guarda()
        if pezzo is None:
            raise ErroreRisolutore("Dopo il segno ^ manca l'esponente.")
        if pezzo == ("op", "("):
            return self._gruppo()
        segno = ""
        if pezzo[0] == "op" and pezzo[1] in "+-":
            segno = self.prendi()[1]
        if not self._inizia_fattore(self.guarda()):
            raise ErroreRisolutore("Dopo il segno ^ manca l'esponente.")
        return segno + self.fattore()

    def fattore(self) -> str:
        """Un numero, una lettera, un gruppo (…) o una funzione applicata, con eventuali ^ e !."""
        tipo, valore = self.guarda()
        if tipo == "funz":
            risultato = self._funzione()
        elif tipo == "op" and valore in "√∛∜":
            self.prendi()
            argomento = self._argomento_radice(valore)
            risultato = {"√": f"sqrt({argomento})", "∛": f"cbrt({argomento})", "∜": f"(({argomento})^(1/4))"}[valore]
        elif tipo == "op" and valore == "(":
            risultato = f"({self._gruppo()})"
        else:
            self.prendi()
            risultato = valore
        while (pezzo := self.guarda()) is not None and pezzo[0] == "op" and pezzo[1] in "^!":
            self.prendi()
            if pezzo[1] == "!":
                risultato = f"factorial({risultato})"
            else:
                risultato = f"({risultato})^({self._esponente()})"
        return risultato

    def _argomento_radice(self, simbolo: str) -> str:
        pezzo = self.guarda()
        if not self._inizia_fattore(pezzo):
            raise ErroreRisolutore(f"Dopo il simbolo {simbolo} manca il numero o la formula di cui fare la radice.")
        if pezzo == ("op", "("):
            argomento = self._gruppo()
            # √(x)^2: l'esponente vale per la radice intera
            return argomento
        return self.fattore()

    def _funzione(self) -> str:
        nome = self.prendi()[1]
        esponente = base = None
        # sin^2 x, sin^-1 x, log_2 x: esponente e base stanno tra il nome e l'argomento
        for _ in range(2):
            pezzo = self.guarda()
            if pezzo == ("op", "^") and esponente is None:
                self.prendi()
                esponente = self._esponente()
            elif pezzo == ("op", "_") and base is None:
                self.prendi()
                base = self._gruppo() if self.guarda() == ("op", "(") else self.fattore()
        pezzo = self.guarda()
        if pezzo == ("op", "("):
            argomento = self._gruppo()
        elif nome in RADICI:
            if not self._inizia_fattore(pezzo):
                raise ErroreRisolutore(f"Dopo {nome} manca l'argomento.")
            argomento = self.fattore()
        else:
            argomento = self._termine()
            if not argomento:
                raise ErroreRisolutore(f'Dopo "{nome}" manca l\'argomento: scrivi ad esempio {nome}(x).')
        if base is not None:
            if nome != "log":
                raise ErroreRisolutore(f"Non capisco l'indice scritto dopo {nome}.")
            applicata = f"log({argomento},{base})"
        else:
            applicata = f"{nome}({argomento})"
        if esponente is not None:
            if esponente.strip("()") == "-1" and nome in INVERSE:
                return f"{INVERSE[nome]}({argomento})"
            return f"({applicata})^({esponente})"
        return applicata

    def _termine(self) -> str:
        """
        L'argomento di una funzione scritta senza parentesi: i fattori che seguono, moltiplicati,
        fino a un + - * / o a un'altra funzione ("sin 2x cos x" -> sin(2x)·cos(x)).
        """
        parti = []
        if (pezzo := self.guarda()) is not None and pezzo[0] == "op" and pezzo[1] in "+-":
            parti.append(self.prendi()[1])
        fattori = []
        while self._inizia_fattore(self.guarda(), anche_funzioni=not fattori):
            fattori.append(self.fattore())
        return "".join(parti) + "*".join(fattori)


def riscrivi(testo: str) -> str:
    """Aggiunge parentesi e segni sottintesi: "sin x cos x" -> "sin(x)*cos(x)", "√x" -> "sqrt(x)"."""
    lettore = _Lettore(_pezzi(testo))
    risultato = lettore.espressione()
    if lettore.guarda() is not None:  # pragma: no cover - espressione() legge sempre fino in fondo
        raise ErroreRisolutore("Non riesco a leggere la fine della formula.")
    return risultato


def in_calcolatrice(testo: str) -> str:
    """Tutti i passaggi insieme: dalla scrittura dello studente a quella "da calcolatrice"."""
    testo = latex_in_testo(testo)
    testo = normalizza_simboli(testo)
    testo = parole_in_simboli(testo)
    testo = testo.replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")").replace(":", "/")
    testo = re.sub(r"\b(?:inf|infinito|infinity)\b", "oo", testo, flags=re.IGNORECASE)
    testo = testo.strip().strip(".;,=").strip()
    # Virgola decimale all'italiana: 0,5 -> 0.5 (una formula non è mai un elenco di numeri)
    testo = re.sub(r"(?<=\d),(?=\d)", ".", testo)
    # Valori assoluti scritti con le barre: |x-1| -> abs(x-1)
    while re.search(r"\|[^|]+\|", testo):
        testo = re.sub(r"\|([^|]+)\|", r"abs(\1)", testo)
    return riscrivi(testo) if testo else ""


def accorcia(testo: str, massimo: int) -> str:
    """
    Accorcia un testo che può contenere formule tra $...$ senza tagliarne una a metà
    (una formula tagliata non si potrebbe mostrare): se il taglio cade dentro una formula,
    tagliamo subito prima.
    """
    if len(testo) <= massimo:
        return testo
    corto = testo[:massimo]
    if corto.count("$") % 2 == 1:
        corto = corto[: corto.rfind("$")]
    return corto.rstrip() + "…"


def senza_accenti(testo: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", testo) if unicodedata.category(c) != "Mn")
