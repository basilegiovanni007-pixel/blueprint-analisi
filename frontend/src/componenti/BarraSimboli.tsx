// Pulsanti per scrivere i simboli matematici senza cercarli sulla tastiera.
// Se nel riquadro c'è del testo selezionato, il simbolo lo "avvolge": selezionando x+1 e
// premendo √ si ottiene √(x+1).
import { useLayoutEffect, useRef, type RefObject } from "react";

type Simbolo = { etichetta: string; prima: string; dopo?: string; titolo: string; soloEsercizi?: boolean };

const SIMBOLI: Simbolo[] = [
  { etichetta: "x²", prima: "^2", titolo: "Al quadrato" },
  { etichetta: "xⁿ", prima: "^(", dopo: ")", titolo: "Esponente" },
  { etichetta: "a⁄b", prima: "(", dopo: ")/()", titolo: "Frazione: numeratore tra le prime parentesi" },
  { etichetta: "√", prima: "√(", dopo: ")", titolo: "Radice quadrata" },
  { etichetta: "∛", prima: "∛(", dopo: ")", titolo: "Radice cubica" },
  { etichetta: "eˣ", prima: "e^(", dopo: ")", titolo: "Esponenziale" },
  { etichetta: "ln", prima: "ln(", dopo: ")", titolo: "Logaritmo naturale" },
  { etichetta: "|x|", prima: "|", dopo: "|", titolo: "Valore assoluto" },
  { etichetta: "π", prima: "π", titolo: "Pi greco" },
  { etichetta: "∞", prima: "∞", titolo: "Infinito", soloEsercizi: true },
  { etichetta: "→", prima: " → ", titolo: "Tende a (per i limiti)", soloEsercizi: true },
  { etichetta: "∫", prima: "∫ ", dopo: " dx", titolo: "Integrale", soloEsercizi: true },
  { etichetta: "∑", prima: "∑ ", titolo: "Serie", soloEsercizi: true },
  { etichetta: "y′", prima: "y'", titolo: "Derivata di y (equazioni differenziali)", soloEsercizi: true },
];

type Props = {
  campo: RefObject<HTMLTextAreaElement | HTMLInputElement | null>;
  valore: string;
  onCambia: (valore: string) => void;
  soloFunzioni?: boolean; // nei Grafici: niente simboli da esercizio (→, ∫, ∑, y′)
};

export default function BarraSimboli({ campo, valore, onCambia, soloFunzioni = false }: Props) {
  // Dove rimettere il cursore dopo l'inserimento: va fatto DOPO che React ha aggiornato il
  // riquadro, altrimenti il cursore finirebbe in fondo al testo
  const cursore = useRef<number | null>(null);

  useLayoutEffect(() => {
    const elemento = campo.current;
    if (elemento && cursore.current !== null) {
      elemento.focus();
      elemento.setSelectionRange(cursore.current, cursore.current);
      cursore.current = null;
    }
  }, [valore, campo]);

  function inserisci({ prima, dopo = "" }: Simbolo) {
    const elemento = campo.current;
    const inizio = elemento?.selectionStart ?? valore.length;
    const fine = elemento?.selectionEnd ?? valore.length;
    const selezionato = valore.slice(inizio, fine);
    // Il cursore va dove si continua a scrivere: dentro le parentesi, se ci sono
    cursore.current = inizio + prima.length + selezionato.length;
    onCambia(valore.slice(0, inizio) + prima + selezionato + dopo + valore.slice(fine));
  }

  return (
    <div className="barra-simboli" role="toolbar" aria-label="Simboli matematici">
      {SIMBOLI.filter((s) => !(soloFunzioni && s.soloEsercizi)).map((simbolo) => (
        <button
          key={simbolo.etichetta}
          type="button"
          className="simbolo"
          title={simbolo.titolo}
          aria-label={simbolo.titolo}
          onMouseDown={(e) => e.preventDefault()} // il riquadro non perde la selezione
          onClick={() => inserisci(simbolo)}
        >
          {simbolo.etichetta}
        </button>
      ))}
    </div>
  );
}
