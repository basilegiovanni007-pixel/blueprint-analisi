// Anteprima sotto il riquadro del Risolutore: mentre lo studente scrive, mostra come l'app
// ha capito l'esercizio (tipo e formula scritta "bene"). Così ci si accorge subito se una
// frazione, una radice o un esponente sono stati letti in modo diverso da come si voleva.
import { useEffect, useState } from "react";

import { anteprima, type Anteprima } from "../api/client";
import Formula from "./Formula";

type Props = {
  testo: string;
  tipo: string;
};

const ATTESA = 450; // millisecondi dall'ultimo tasto premuto prima di chiedere l'anteprima

export default function AnteprimaEsercizio({ testo, tipo }: Props) {
  const [capito, setCapito] = useState<Anteprima | null>(null);
  const [problema, setProblema] = useState("");

  useEffect(() => {
    if (testo.trim().length < 3) {
      setCapito(null);
      setProblema("");
      return;
    }
    let annullata = false; // se lo studente scrive ancora, la risposta vecchia non serve più
    const timer = window.setTimeout(async () => {
      try {
        const risposta = await anteprima(testo, tipo);
        if (!annullata) {
          setCapito(risposta);
          setProblema("");
        }
      } catch (e) {
        if (!annullata) {
          setCapito(null);
          setProblema((e as Error).message);
        }
      }
    }, ATTESA);
    return () => {
      annullata = true;
      window.clearTimeout(timer);
    };
  }, [testo, tipo]);

  if (capito) {
    return (
      <div className="anteprima" aria-live="polite">
        <span className="anteprima-etichetta">Ho capito · {capito.descrizione}</span>
        <Formula blocco latex={capito.latex} />
      </div>
    );
  }
  if (problema) {
    return (
      <p className="anteprima anteprima-dubbio" aria-live="polite">
        <span className="anteprima-etichetta">Non ho ancora capito</span> {problema}
      </p>
    );
  }
  return null;
}
