// Mostra un testo che contiene formule in linea scritte tra simboli di dollaro.
// Esempio: "Poniamo $u = x^2$ e deriviamo" -> testo normale + formula KaTeX + testo normale.
import Formula from "./Formula";

// Frazioni, integrali, somme e limiti in mezzo al testo verrebbero rimpiccioliti (come fa
// LaTeX in una riga): li mostriamo a grandezza piena, così si leggono bene
const STRUTTURE = /\\(?:[dtc]?frac|int|iint|oint|sum|prod|lim|sqrt|binom)(?![A-Za-z])/;

export default function TestoConFormule({ testo }: { testo: string }) {
  // split("$") divide il testo: i pezzi in posizione dispari (1, 3, 5...) sono le formule
  const pezzi = testo.split("$");
  return (
    <>
      {pezzi.map((pezzo, i) =>
        i % 2 === 1 ? (
          <Formula key={i} latex={STRUTTURE.test(pezzo) ? `\\displaystyle ${pezzo}` : pezzo} />
        ) : (
          <span key={i}>{pezzo}</span>
        ),
      )}
    </>
  );
}
