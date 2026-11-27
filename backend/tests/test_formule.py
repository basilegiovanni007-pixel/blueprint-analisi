"""
Test della lettura delle formule: ogni modo di scriverle (LaTeX, simboli, parole),
le equazioni di Word, le formule lette dalle immagini (con i modelli Pix2Text, se ci sono).
"""

import io
from pathlib import Path

import docx
import pymupdf
import pytest
import sympy
from lxml import etree

from app.magazzino import formule
from app.magazzino.blocchi import dividi_in_blocchi
from app.magazzino.estrazione import estrai
from app.risolutore.interpreta import interpreta, leggi_espressione
from app.risolutore.modelli import ErroreRisolutore
from app.risolutore.scrittura import accorcia

x, y, n, theta = sympy.symbols("x y n theta")
sqrt, sin, cos, log, exp = sympy.sqrt, sympy.sin, sympy.cos, sympy.log, sympy.exp

# ---------- tutte le scritture di una formula ----------

SCRITTURE = [
    # esponenti
    ("x^2", x**2), ("x²", x**2), ("x⁴", x**4), ("x¹⁰", x**10), ("xⁿ", x**n), ("eˣ", exp(x)), ("e⁻ˣ", exp(-x)),
    ("e^-x", exp(-x)), ("x^-1", 1 / x), ("x⁻¹", 1 / x), ("x^{2}", x**2), ("x**2", x**2), ("x^½", sqrt(x)),
    # frazioni
    ("(x+1)/(x-1)", (x + 1) / (x - 1)), ("½x", x / 2), ("¾", sympy.Rational(3, 4)), ("1⁄x", 1 / x),
    (r"\frac{1}{x}", 1 / x), (r"\frac12", sympy.Rational(1, 2)), (r"\dfrac{x+1}{x-1}", (x + 1) / (x - 1)),
    (r"{x+1 \over x}", (x + 1) / x), (r"\frac{\sin x}{x}", sin(x) / x), ("x÷2", x / 2),
    # radici
    ("√x", sqrt(x)), ("√(x+1)", sqrt(x + 1)), ("2√x", 2 * sqrt(x)), ("√x+1", sqrt(x) + 1), ("1/√x", 1 / sqrt(x)),
    ("∛x", sympy.cbrt(x)), ("∛(x²+1)", sympy.cbrt(x**2 + 1)), ("∜x", x ** sympy.Rational(1, 4)),
    (r"\sqrt x", sqrt(x)), (r"\sqrt2", sqrt(2)), (r"\sqrt[3]{x}", sympy.cbrt(x)), ("√(1−x²)", sqrt(1 - x**2)),
    ("radice quadrata di (x+1)", sqrt(x + 1)), ("radice di x + 1", sqrt(x) + 1),
    # funzioni, anche senza parentesi e con le potenze
    ("sin x cos x", sin(x) * cos(x)), ("x sin x", x * sin(x)), ("xsin(x)", x * sin(x)), ("sen²x", sin(x) ** 2),
    (r"\sin^2 x", sin(x) ** 2), ("sin⁻¹(x)", sympy.asin(x)), ("tan^{-1} x", sympy.atan(x)), ("tg x", sympy.tan(x)),
    ("sh x", sympy.sinh(x)), ("Ch(x)", sympy.cosh(x)), ("ln²x", log(x) ** 2), ("log₂x", log(x, 2)),
    (r"\log_{2} x", log(x, 2)), (r"\operatorname{arctg} x", sympy.atan(x)), (r"\mathrm{e}^x", exp(x)),
    (r"\ln\left(1+x\right)", log(1 + x)), (r"e^{-\frac{x^2}{2}}", exp(-(x**2) / 2)),
    # simboli, lettere greche, virgola decimale
    ("2·x", 2 * x), ("x − 1", x - 1), ("|x−1|", sympy.Abs(x - 1)), ("2π", 2 * sympy.pi), ("sin θ", sin(theta)),
    ("0,5x", x / 2), ("1,5", sympy.Rational(3, 2)), ("[x+1]/2", (x + 1) / 2), ("1/n!", 1 / sympy.factorial(n)),
    # a parole
    ("x al quadrato più 1", x**2 + 1), ("1 fratto x", 1 / x), ("e alla x", exp(x)),
]  # fmt: skip


@pytest.mark.parametrize("scritto,atteso", SCRITTURE, ids=[s for s, _ in SCRITTURE])
def test_ogni_scrittura_della_formula(scritto, atteso):
    assert sympy.simplify(leggi_espressione(scritto) - atteso) == 0


def test_maiuscole_sono_variabili():
    """Una "I" (magari un 1 letto male da una scansione) non è l'unità immaginaria."""
    assert leggi_espressione("x - I").free_symbols == {x, sympy.Symbol("I")}


def test_scritture_ambigue_spiegate():
    with pytest.raises(ErroreRisolutore, match=r"x\^2 per la potenza oppure 2x"):
        leggi_espressione("x2")
    with pytest.raises(ErroreRisolutore, match="Non riconosco"):
        leggi_espressione("x + dove")
    with pytest.raises(ErroreRisolutore, match="manca"):
        leggi_espressione("√")


ESERCIZI = [
    ("∫₀¹ x² dx", "integrale", sympy.Rational(1, 3)),
    (r"\int_0^{\pi} \sin^2 x \, dx", "integrale", sympy.pi / 2),
    (r"\lim_{x \to 0} \frac{\sin x}{x}", "limite", 1),
    ("lim x→0⁺ x ln x", "limite", 0),
    (r"\lim_{x\to+\infty}\left(1+\frac{1}{x}\right)^x", "limite", sympy.E),
    ("limite per x che tende a 0 di (eˣ − 1)/x", "limite", 1),
    (r"\frac{d}{dx} \ln(\cos x)", "derivata", None),
    ("derivata di sen²x cos x", "derivata", None),
    (r"\sum_{n=1}^{\infty} \frac{1}{n^2}", "serie", None),
    ("∑ (−1)ⁿ/n", "serie", None),
    (r"y^{\prime\prime}+4y=0, y(0)=1, y^{\prime}(0)=0", "edo", None),
    ("y′ = x·y, y(0) = 1", "edo", None),
]


@pytest.mark.parametrize("testo,tipo,valore", ESERCIZI, ids=[e[0] for e in ESERCIZI])
def test_esercizi_scritti_in_ogni_modo(testo, tipo, valore):
    problema = interpreta(testo)
    assert problema.tipo == tipo
    if valore is not None:
        if tipo == "integrale":
            calcolato = sympy.integrate(problema.funzione, (problema.variabile, problema.estremo_a, problema.estremo_b))
        else:
            calcolato = sympy.limit(problema.funzione, problema.variabile, problema.punto, problema.direzione)
        assert sympy.simplify(calcolato - valore) == 0


def test_esercizio_da_file_senza_le_righe_dopo_la_formula():
    """Letto da un file: la riga dopo la formula (un suggerimento) non fa parte dell'esercizio."""
    problema = interpreta("Studiare la serie $\\sum_{n=1}^{\\infty}\\frac{1}{n^{2}}$\nRicordare che la derivata è lineare.")
    assert problema.tipo == "serie"
    assert sympy.simplify(problema.funzione - 1 / n**2) == 0


def test_anteprima(client):
    risposta = client.post("/api/risolutore/anteprima", json={"testo": "∫₀¹ x²√(1+x) dx"})
    assert risposta.status_code == 200
    assert risposta.json()["descrizione"] == "Integrale"
    assert r"\sqrt{x + 1}" in risposta.json()["latex"]
    assert client.post("/api/risolutore/anteprima", json={"testo": "x +* 2"}).status_code == 422


def test_accorcia_senza_tagliare_le_formule():
    testo = "Il limite $\\lim_{x \\to 0}\\frac{\\sin x}{x}$ vale 1"
    corto = accorcia(testo, 20)
    assert corto.count("$") % 2 == 0 and corto.endswith("…")
    assert accorcia("breve", 20) == "breve"


# ---------- equazioni di Word ----------

NS = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'


def _r(testo: str) -> str:
    return f"<m:r><m:t>{testo}</m:t></m:r>"


EQUAZIONI_WORD = {
    "radice": f"<m:oMath {NS}>{_r('f(x)=')}<m:f><m:num>{_r('1')}</m:num><m:den><m:rad><m:deg/><m:e>{_r('1−')}"
    f"<m:sSup><m:e>{_r('x')}</m:e><m:sup>{_r('2')}</m:sup></m:sSup></m:e></m:rad></m:den></m:f></m:oMath>",
    "limite": f"<m:oMath {NS}><m:func><m:fName><m:limLow><m:e>{_r('lim')}</m:e><m:lim>{_r('x→0')}</m:lim></m:limLow>"
    f"</m:fName><m:e><m:f><m:num><m:func><m:fName>{_r('sin')}</m:fName><m:e>{_r('x')}</m:e></m:func></m:num>"
    f"<m:den>{_r('x')}</m:den></m:f></m:e></m:func></m:oMath>",
    "serie": f"<m:oMath {NS}><m:nary><m:naryPr><m:chr m:val=\"∑\"/></m:naryPr><m:sub>{_r('n=1')}</m:sub>"
    f"<m:sup>{_r('∞')}</m:sup><m:e><m:f><m:num>{_r('1')}</m:num><m:den><m:sSup><m:e>{_r('n')}</m:e>"
    f"<m:sup>{_r('2')}</m:sup></m:sSup></m:den></m:f></m:e></m:nary></m:oMath>",
}


def test_equazioni_di_word(tmp_path):
    documento = docx.Document()
    for nome, xml in EQUAZIONI_WORD.items():
        paragrafo = documento.add_paragraph(f"Esercizio ({nome}): calcola ")
        paragrafo._p.append(etree.fromstring(xml))
        paragrafo.add_run(" e commenta.")
    tabella = documento.add_table(rows=1, cols=1)  # anche le formule nelle tabelle
    tabella.cell(0, 0).paragraphs[0]._p.append(etree.fromstring(EQUAZIONI_WORD["radice"]))
    percorso = tmp_path / "equazioni.docx"
    documento.save(percorso)

    paragrafi = [testo for _, testo in estrai(percorso).paragrafi]
    assert len(paragrafi) == 4
    assert paragrafi[0].startswith("Esercizio (radice): calcola $") and paragrafi[0].endswith("$ e commenta.")
    funzione = leggi_espressione(paragrafi[0].split("$")[1].split("=")[1])
    assert sympy.simplify(funzione - 1 / sqrt(1 - x**2)) == 0
    assert interpreta(paragrafi[1].split("$")[1]).tipo == "limite"
    assert interpreta(paragrafi[2].split("$")[1]).tipo == "serie"
    assert paragrafi[3].startswith("$f(x)=")


# ---------- pulizia delle letture ----------


@pytest.mark.parametrize(
    "letto,pulito",
    [
        (r"\frac { 1 } { \sqrt { 1 - x ^ { 2 } } }", r"\frac{1}{\sqrt{1 - x^{2}}}"),
        (r"\underset{\mathrm{x\to0}}{\operatorname*{l i m}}\frac{s i n\mathrm{\boldmath x}}{x}", r"\lim_{x\to0}\frac{\sin x}{x}"),
        (r"{\int_{0}}^{1}x^{2}\sqrt{\overline{1+x}}d x .", r"\int_{0}^{1}x^{2}\sqrt{1+x}dx"),
        (r"\begin{array}{c}{{f(x)=x^{2}}}\end{array}", "f(x)=x^{2}"),
        (r": \lim_{x \to 0}\frac{1}{x}", r"\lim_{x \to 0}\frac{1}{x}"),
    ],
)
def test_pulizia_del_latex_letto(letto, pulito):
    assert formule.pulisci_latex(letto) == pulito


def test_letture_sbagliate_scartate():
    buona = formule.FormulaLetta(r"\frac{1}{\sqrt{1-x^{2}}}", 0.97)
    assert formule.accettabile(buona)
    assert not formule.accettabile(formule.FormulaLetta(buona.latex, 0.5))  # poco sicura
    assert not formule.accettabile(formule.FormulaLetta(r"\clubsuit", 0.99))  # un simbolo isolato
    assert not formule.accettabile(formule.FormulaLetta(r"\mathfrak{F}(\mathfrak{b})=1", 0.95))  # lettere strane
    assert not formule.accettabile(formule.FormulaLetta(r"\mathrm{tin}\,\mathrm{tin}\,\mathrm{tin}\,\mathrm{tin}\,\mathrm{tin}\,\mathrm{tin}", 0.95))
    assert not formule.accettabile(formule.FormulaLetta(r"\mathrm{questa~frase~parla~di~altro~e~basta}", 0.95))
    assert not formule.accettabile(formule.FormulaLetta(r"\begin{array}{l}{a=1}\\{b=2}\end{array}", 0.95))


def test_blocchi_divisi_alle_intestazioni_interne():
    """Un foglio di esercizi letto come un unico paragrafo viene diviso a ogni "Esercizio"."""
    foglio = "Foglio 3\nEsercizio 1. Calcolare $\\int x dx$\nEsercizio 2. Derivare $x^2$\nSvolgimento: si applica la regola."
    blocchi = dividi_in_blocchi([(1, foglio)])
    assert [b.testo.split("\n")[0] for b in blocchi] == ["Foglio 3", "Esercizio 1. Calcolare $\\int x dx$", "Esercizio 2. Derivare $x^2$"]
    assert blocchi[2].testo.endswith("Svolgimento: si applica la regola.")  # lo svolgimento resta con il suo esercizio


# ---------- formule lette dalle immagini (servono i modelli) ----------

serve_modelli = pytest.mark.skipif(not formule.disponibili(), reason="modelli delle formule non scaricati")
FONT = Path(r"C:\Windows\Fonts\times.ttf")


def _foglio_stampato() -> bytes:
    """Un PDF "scritto al computer" con una frazione vera: numeratore, riga disegnata, denominatore."""
    pdf = pymupdf.open()
    pagina = pdf.new_page(width=595, height=842)
    pagina.insert_font(fontname="tr", fontfile=str(FONT))
    testo = "Esercizio 1. Calcolare la derivata di f(x) = "
    pagina.insert_text((60, 100), testo, fontname="tr", fontsize=12)
    # La frazione subito dopo "f(x) =", con la riga all'altezza del segno = (come in LaTeX)
    x0 = 60 + pymupdf.Font(fontfile=str(FONT)).text_length(testo, fontsize=12) + 2
    pagina.insert_text((x0 + 3, 92), "x² + 1", fontname="tr", fontsize=12)
    pagina.draw_line((x0, 96), (x0 + 38, 96), width=0.6)
    pagina.insert_text((x0 + 5, 108), "x − 2", fontname="tr", fontsize=12)
    pagina.insert_text((60, 150), "Ricordare la regola di derivazione del quoziente.", fontname="tr", fontsize=12)
    dati = io.BytesIO()
    pdf.save(dati)
    return dati.getvalue()


@serve_modelli
@pytest.mark.skipif(not FONT.exists(), reason="font Times New Roman non disponibile")
def test_frazione_di_un_pdf_scritto_al_computer(tmp_path):
    percorso = tmp_path / "foglio.pdf"
    percorso.write_bytes(_foglio_stampato())
    # Senza i modelli il testo del PDF darebbe "f(x) = x² + 1" e "x − 2" su due righe diverse
    estrazione = estrai(percorso)
    assert estrazione.pagine_formule == 1
    testo = "\n".join(t for _, t in estrazione.paragrafi)
    assert "Ricordare la regola di derivazione del quoziente." in testo  # il testo normale resta esatto
    problema = interpreta(testo.split("\n")[0])
    assert problema.tipo == "derivata"
    assert sympy.simplify(problema.funzione - (x**2 + 1) / (x - 2)) == 0


@serve_modelli
def test_formula_letta_da_un_immagine():
    """Una formula disegnata (come in una foto) viene letta in LaTeX."""
    pdf = pymupdf.open()
    pagina = pdf.new_page(width=200, height=80)
    pagina.insert_text((20, 30), "1", fontsize=16)
    pagina.draw_line((10, 36), (60, 36), width=0.8)
    pagina.insert_text((15, 58), "x + 1", fontsize=16)
    foto = pagina.get_pixmap(dpi=200)
    from PIL import Image

    immagine = Image.frombytes("RGB", (foto.width, foto.height), foto.samples)
    letta = formule.leggi([immagine])[0]
    assert letta.sicurezza > 0.7
    assert sympy.simplify(leggi_espressione(letta.latex) - 1 / (x + 1)) == 0


# ---------- "Solo le formule": scegliere una formula da un file con anche del testo ----------

APPUNTI_MISTI = r"""Appunti sulle derivate
La derivata di $f(x)=\frac{x^2+1}{x-1}$ si calcola con la regola del quoziente, dove $x$ è reale.
Ricordiamo che $\lim_{x \to 0}\frac{\sin x}{x}=1$ e che $\int_0^1 x^2 dx$ vale un terzo.
Si consideri poi la funzione $g(x)=e^{-x^2}$.
Di nuovo: $f(x)=\frac{x^2+1}{x-1}$
"""


def test_formule_del_file_senza_il_testo():
    from app.risolutore.da_file import trova_formule

    formule = trova_formule(APPUNTI_MISTI)
    # $x$ non è una formula da analizzare e la formula ripetuta compare una volta sola
    assert [f["latex"] for f in formule] == [
        r"f(x)=\frac{x^2+1}{x-1}",
        r"\lim_{x \to 0}\frac{\sin x}{x}=1",
        r"\int_0^1 x^2 dx",
        r"g(x)=e^{-x^2}",
    ]
    tipi = [f["tipo"] for f in formule]
    # La derivata si capisce dalla frase che precede la formula; il limite "= 1" diventa da calcolare
    assert tipi == ["derivata", "limite", "integrale", None]
    assert formule[0]["testo"] == r"La derivata di $f(x)=\frac{x^2+1}{x-1}$"
    assert formule[1]["testo"] == r"\lim_{x \to 0}\frac{\sin x}{x}"
    assert formule[3]["contesto"] == "Si consideri poi la funzione"
    # La formula "da sola" si risolve scegliendo il tipo dal menu
    assert interpreta(formule[3]["testo"], "derivata").tipo == "derivata"


def test_formule_dal_server(client):
    risposta = client.post("/api/risolutore/da-file", files={"file": ("appunti.md", APPUNTI_MISTI.encode("utf-8"))})
    assert risposta.status_code == 200
    dati = risposta.json()
    assert len(dati["esercizi"]) == 1  # nessun esercizio numerato: tutto il file è un blocco
    assert len(dati["formule"]) == 4
    assert dati["formule"][2]["descrizione"] == "Integrale"


# ---------- le stesse scritture nei Grafici ----------


@pytest.mark.parametrize(
    "scritto,js",
    [("x²·e⁻ˣ", "x^2*exp(-x)"), ("√(1−x²)", "sqrt(1 - x^2)"), ("sen²x + cos x", "sin(x)^2 + cos(x)"), ("½x³ − 2x", "x^3/2 - 2*x")],
)
def test_grafici_con_ogni_scrittura(client, scritto, js):
    risposta = client.post("/api/grafici/funzione", json={"testo": scritto})
    assert risposta.status_code == 200
    assert risposta.json()["js"] == js


def test_radice_cubica_disegnata_anche_per_x_negativi(client):
    """∛x si disegna con cbrt: con x^(1/3) il browser non avrebbe valori per x < 0."""
    assert client.post("/api/grafici/funzione", json={"testo": "∛x + 1"}).json()["js"] == "cbrt(x) + 1"


def test_studio_di_funzione_in_latex(client):
    risposta = client.post("/api/grafici/studio", json={"testo": r"\frac{x^2-1}{x^2+1}"})
    assert risposta.status_code == 200
    assert risposta.json()["funzione"]["latex"] == r"\frac{x^{2} - 1}{x^{2} + 1}"
