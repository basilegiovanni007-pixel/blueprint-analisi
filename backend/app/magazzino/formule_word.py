"""
Le equazioni dei file Word (.docx).

Word non salva le formule come testo ma in un formato suo (OMML, "Office Math"), fatto
di blocchi: frazione (numeratore e denominatore), radice, esponente, integrale... La
libreria che legge i .docx le ignora: qui le traduciamo in LaTeX, che l'app sa mostrare
(con KaTeX) e calcolare. Nel testo del paragrafo ogni formula finisce tra due $:
"La derivata di $\\frac{1}{x}$ è..."
"""

from xml.etree.ElementTree import Element

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

# Simboli degli operatori "grandi" (integrali, sommatorie) -> comando LaTeX
OPERATORI_GRANDI = {"∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint", "∑": r"\sum", "∏": r"\prod", "⋃": r"\bigcup", "⋂": r"\bigcap"}
ACCENTI = {"̂": r"\hat", "̄": r"\bar", "̇": r"\dot", "̈": r"\ddot", "⃗": r"\vec", "̃": r"\tilde", "ˆ": r"\hat", "¯": r"\bar"}
FUNZIONI_NOTE = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "ln", "log", "exp", "lim", "max", "min", "sup", "inf", "det"}


def _figli(elemento: Element, nome: str) -> list[Element]:
    return [figlio for figlio in elemento if figlio.tag == M + nome]


def _figlio(elemento: Element, nome: str) -> Element | None:
    trovati = _figli(elemento, nome)
    return trovati[0] if trovati else None


def _proprieta(elemento: Element, contenitore: str, nome: str, predefinito: str | None) -> str | None:
    """Legge una proprietà come <m:dPr><m:begChr m:val="["/></m:dPr>."""
    proprieta = _figlio(elemento, contenitore)
    if proprieta is not None and (valore := _figlio(proprieta, nome)) is not None:
        return valore.get(M + "val", "")
    return predefinito


def _contenuto(elemento: Element | None) -> str:
    """Traduce in LaTeX tutti i figli di un elemento, uno dopo l'altro."""
    if elemento is None:
        return ""
    return "".join(_traduci(figlio) for figlio in elemento)


def _traduci(elemento: Element) -> str:
    nome = elemento.tag.replace(M, "")
    if elemento.tag.endswith("Pr"):  # proprietà di formato: non contengono formule
        return ""
    if nome == "r":  # un pezzo di testo della formula
        testo = "".join(t.text or "" for t in elemento.iter(M + "t"))
        if testo.strip() in FUNZIONI_NOTE:
            return f"\\{testo.strip()} "
        return testo
    if nome == "f":  # frazione
        return f"\\frac{{{_contenuto(_figlio(elemento, 'num'))}}}{{{_contenuto(_figlio(elemento, 'den'))}}}"
    if nome == "rad":  # radice, con l'indice se non è quadrata
        indice = _contenuto(_figlio(elemento, "deg")).strip()
        radicando = _contenuto(_figlio(elemento, "e"))
        return f"\\sqrt[{indice}]{{{radicando}}}" if indice else f"\\sqrt{{{radicando}}}"
    if nome == "sSup":
        return f"{{{_contenuto(_figlio(elemento, 'e'))}}}^{{{_contenuto(_figlio(elemento, 'sup'))}}}"
    if nome == "sSub":
        return f"{{{_contenuto(_figlio(elemento, 'e'))}}}_{{{_contenuto(_figlio(elemento, 'sub'))}}}"
    if nome == "sSubSup":
        base = _contenuto(_figlio(elemento, "e"))
        return f"{{{base}}}_{{{_contenuto(_figlio(elemento, 'sub'))}}}^{{{_contenuto(_figlio(elemento, 'sup'))}}}"
    if nome == "sPre":
        base = _contenuto(_figlio(elemento, "e"))
        return f"{{}}_{{{_contenuto(_figlio(elemento, 'sub'))}}}^{{{_contenuto(_figlio(elemento, 'sup'))}}}{base}"
    if nome == "d":  # parentesi (tonde, quadre, graffe, valore assoluto...) con eventuali separatori
        apri = _proprieta(elemento, "dPr", "begChr", "(")
        chiudi = _proprieta(elemento, "dPr", "endChr", ")")
        separatore = _proprieta(elemento, "dPr", "sepChr", ",")
        dentro = separatore.join(_contenuto(e) for e in _figli(elemento, "e"))
        apri = {"{": r"\{", "": "."}.get(apri, apri)
        chiudi = {"}": r"\}", "": "."}.get(chiudi, chiudi)
        return f"\\left{apri}{dentro}\\right{chiudi}"
    if nome == "func":  # funzione applicata: sin x, ln(x), lim_{x→0} ...
        return f"{_contenuto(_figlio(elemento, 'fName'))}{{{_contenuto(_figlio(elemento, 'e'))}}}"
    if nome == "nary":  # integrali, sommatorie, produttorie con i loro estremi
        simbolo = _proprieta(elemento, "naryPr", "chr", "∫") or "∫"
        comando = OPERATORI_GRANDI.get(simbolo, simbolo)
        sotto = _contenuto(_figlio(elemento, "sub"))
        sopra = _contenuto(_figlio(elemento, "sup"))
        estremi = (f"_{{{sotto}}}" if sotto else "") + (f"^{{{sopra}}}" if sopra else "")
        return f"{comando}{estremi} {_contenuto(_figlio(elemento, 'e'))}"
    if nome == "limLow":  # es. lim con sotto x→0
        base = _contenuto(_figlio(elemento, "e")).strip()
        return f"{base}_{{{_contenuto(_figlio(elemento, 'lim'))}}}"
    if nome == "limUpp":
        return f"{_contenuto(_figlio(elemento, 'e'))}^{{{_contenuto(_figlio(elemento, 'lim'))}}}"
    if nome == "acc":  # accento sopra una lettera: x̂, x̄, v⃗
        accento = _proprieta(elemento, "accPr", "chr", "̂")
        return f"{ACCENTI.get(accento, r'\hat')}{{{_contenuto(_figlio(elemento, 'e'))}}}"
    if nome == "bar":
        return f"\\overline{{{_contenuto(_figlio(elemento, 'e'))}}}"
    if nome == "eqArr":  # più equazioni una sotto l'altra (es. sistemi)
        return r" \\ ".join(_contenuto(e) for e in _figli(elemento, "e"))
    if nome == "m":  # matrice
        righe = [" & ".join(_contenuto(e) for e in _figli(riga, "e")) for riga in _figli(elemento, "mr")]
        return r"\begin{pmatrix}" + r" \\ ".join(righe) + r"\end{pmatrix}"
    # box, borderBox, groupChr, phant, e, num, den... : conta solo il contenuto
    return _contenuto(elemento)


def omml_in_latex(formula: Element) -> str:
    """Traduce una formula di Word (<m:oMath>) in LaTeX."""
    return " ".join(_contenuto(formula).split())


def testo_con_formule(paragrafo: Element) -> str:
    """
    Il testo di un paragrafo di Word, con le equazioni tradotte in LaTeX tra due $.
    Legge il paragrafo nell'ordine in cui è scritto (testo, formula, testo...).
    """
    parti: list[str] = []

    def visita(elemento: Element) -> None:
        tag = elemento.tag
        if tag == M + "oMath":
            parti.append(f"${omml_in_latex(elemento)}$")
        elif tag == M + "oMathPara":
            for formula in elemento.iter(M + "oMath"):
                parti.append(f" ${omml_in_latex(formula)}$ ")
        elif tag == W + "t":
            parti.append(elemento.text or "")
        elif tag == W + "tab":
            parti.append(" ")
        elif tag in (W + "br", W + "cr"):
            parti.append("\n")
        elif tag in (W + "del", W + "delText", W + "instrText") or tag.endswith("Pr"):
            return  # testo cancellato con le revisioni, codici dei campi, formati
        else:
            for figlio in elemento:
                visita(figlio)

    visita(paragrafo)
    return "".join(parti)
