// "Risolvi da file": lo studente carica un foglio di esercizi, degli appunti o una dispensa
// (PDF, Word, testo, foto...). L'app elenca gli esercizi trovati e, a parte, tutte le formule
// (ignorando il testo): lo studente sceglie cosa risolvere, cliccando oppure scrivendo il numero.
import { useRef, useState, type FormEvent } from "react";

import { leggiEserciziDaFile, type EsercizioDaFile, type FormulaDaFile } from "../api/client";
import Formula from "./Formula";
import TestoConFormule from "./TestoConFormule";

type Props = {
  onScelto: (testo: string) => void; // chiamata quando lo studente sceglie un esercizio
  // Esercizio letto da una foto: va messo nel riquadro per essere controllato prima di risolverlo
  onDaControllare: (testo: string) => void;
  // Formula scelta dall'elenco "Solo le formule" (daFoto: letta da una foto, da controllare)
  onFormula: (formula: FormulaDaFile, daFoto: boolean) => void;
};

// Formati accettati: documenti con testo e foto (il testo delle foto viene riconosciuto con l'OCR)
const FORMATI = ".pdf,.docx,.txt,.md,.tex,.jpg,.jpeg,.png,.webp,.heic";

type Vista = "esercizi" | "formule";

export default function EserciziDaFile({ onScelto, onDaControllare, onFormula }: Props) {
  const [daFoto, setDaFoto] = useState(false); // gli esercizi vengono da una foto?
  const [nomeFile, setNomeFile] = useState("");
  const [esercizi, setEsercizi] = useState<EsercizioDaFile[]>([]);
  const [formule, setFormule] = useState<FormulaDaFile[]>([]);
  const [vista, setVista] = useState<Vista>("esercizi");
  const [scelto, setScelto] = useState<string | null>(null); // es. "esercizio-2" o "formula-5"
  const [richiesta, setRichiesta] = useState(""); // ciò che lo studente scrive nella casella
  const [errore, setErrore] = useState("");
  const [inCorso, setInCorso] = useState(false);
  const [sopra, setSopra] = useState(false);
  const campoFile = useRef<HTMLInputElement>(null);

  async function leggi(file: File | undefined) {
    if (!file) return;
    setInCorso(true);
    setErrore("");
    setEsercizi([]);
    setFormule([]);
    setScelto(null);
    try {
      const risposta = await leggiEserciziDaFile(file);
      setNomeFile(risposta.nome_file);
      setEsercizi(risposta.esercizi);
      setFormule(risposta.formule);
      setDaFoto(risposta.letto_con_ocr);
      if (risposta.esercizi.length === 1 && risposta.formule.length > 1) {
        // Nessun esercizio numerato ma tante formule (appunti, dispense): si sceglie la formula
        setVista("formule");
      } else {
        setVista("esercizi");
        // Un solo esercizio (e al massimo una formula): non c'è niente da scegliere
        if (risposta.esercizi.length === 1) scegli(risposta.esercizi[0], risposta.letto_con_ocr);
      }
    } catch (e) {
      setErrore((e as Error).message);
    }
    setInCorso(false);
  }

  function scegli(esercizio: EsercizioDaFile, foto = daFoto) {
    setScelto(`esercizio-${esercizio.numero}`);
    setErrore("");
    // Da una foto le formule possono essere lette male: l'esercizio va prima controllato,
    // quindi lo mettiamo nel riquadro senza risolverlo subito
    if (foto) onDaControllare(esercizio.testo);
    else onScelto(esercizio.testo);
  }

  function scegliFormula(formula: FormulaDaFile) {
    setScelto(`formula-${formula.numero}`);
    setErrore("");
    onFormula(formula, daFoto);
  }

  // Lo studente ha scritto qualcosa tipo "il 3" oppure "formula 2": cerchiamo il numero
  function scegliDaTesto(evento: FormEvent) {
    evento.preventDefault();
    const numero = Number(richiesta.match(/\d+/)?.[0]);
    const elenco = vista === "formule" ? formule : esercizi;
    const trovato = elenco.find((e) => e.numero === numero);
    if (!trovato) {
      const numeri = elenco.map((e) => e.numero).join(", ");
      setErrore(`Non trovo quel numero. Puoi scegliere tra: ${numeri}.`);
      return;
    }
    if (vista === "formule") scegliFormula(trovato as FormulaDaFile);
    else scegli(trovato as EsercizioDaFile);
    setRichiesta("");
  }

  const mostraScelta = esercizi.length > 1 || formule.length > 1;

  return (
    <div>
      <div
        className={"zona-rilascio compatta" + (sopra ? " sopra" : "")}
        role="button"
        tabIndex={0}
        onClick={() => campoFile.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && campoFile.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setSopra(true);
        }}
        onDragLeave={() => setSopra(false)}
        onDrop={(e) => {
          e.preventDefault();
          setSopra(false);
          leggi(e.dataTransfer.files[0]);
        }}
      >
        <strong>{inCorso ? "Leggo il file…" : "Trascina qui un file di esercizi o di appunti"}</strong>
        <span className="nota">
          oppure clicca per sceglierlo · .pdf .docx .txt .md .tex · anche una foto del foglio
        </span>
        <input
          ref={campoFile}
          type="file"
          hidden
          accept={FORMATI}
          onChange={(e) => {
            leggi(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </div>

      {errore && <p className="messaggio-errore" style={{ marginTop: 14 }}>{errore}</p>}

      {mostraScelta && (
        <div className="scelta-esercizio">
          {formule.length > 1 && (
            <div className="schede-vista" role="tablist" aria-label="Cosa elencare">
              <button
                role="tab"
                aria-selected={vista === "esercizi"}
                className={"scheda-vista" + (vista === "esercizi" ? " attiva" : "")}
                onClick={() => setVista("esercizi")}
              >
                Esercizi ({esercizi.length})
              </button>
              <button
                role="tab"
                aria-selected={vista === "formule"}
                className={"scheda-vista" + (vista === "formule" ? " attiva" : "")}
                onClick={() => setVista("formule")}
              >
                Solo le formule ({formule.length})
              </button>
            </div>
          )}

          {vista === "esercizi" ? (
            <>
              <p>
                In <strong>{nomeFile}</strong> ho trovato{" "}
                {esercizi.length === 1 ? "un solo blocco di testo, senza esercizi numerati" : `${esercizi.length} esercizi`}.{" "}
                {daFoto ? "Quale vuoi controllare e risolvere?" : "Quale risolvo?"}
              </p>
              <ul className="elenco-esercizi">
                {esercizi.map((esercizio) => (
                  <li key={esercizio.numero}>
                    <button
                      className={"esercizio" + (scelto === `esercizio-${esercizio.numero}` ? " scelto" : "")}
                      onClick={() => scegli(esercizio)}
                    >
                      <span className="passaggio-numero">{String(esercizio.numero).padStart(2, "0")}</span>
                      <span>
                        <TestoConFormule testo={esercizio.testo} />
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <>
              <p>
                In <strong>{nomeFile}</strong> ho trovato {formule.length} formule (il testo l'ho tralasciato).
                Quale vuoi analizzare?
              </p>
              <ul className="elenco-esercizi">
                {formule.map((formula) => (
                  <li key={formula.numero}>
                    <button
                      className={"esercizio formula-da-file" + (scelto === `formula-${formula.numero}` ? " scelto" : "")}
                      onClick={() => scegliFormula(formula)}
                    >
                      <span className="passaggio-numero">{String(formula.numero).padStart(2, "0")}</span>
                      <span className="formula-da-file-corpo">
                        <span className="formula-scorrevole">
                          <Formula latex={`\\displaystyle ${formula.latex}`} />
                        </span>
                        <span className="nota">
                          {formula.descrizione ? (
                            <span className="formula-tipo">{formula.descrizione}</span>
                          ) : (
                            <span className="formula-tipo da-scegliere">scegli tu cosa calcolare</span>
                          )}
                          {formula.contesto && <> · «{formula.contesto}»</>}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}

          <form className="riga-ricerca" onSubmit={scegliDaTesto}>
            <input
              className="campo-ricerca"
              value={richiesta}
              onChange={(e) => setRichiesta(e.target.value)}
              placeholder={vista === "formule" ? 'Oppure scrivi quale: "la 4"' : 'Oppure scrivi quale: "risolvi il 3"'}
              aria-label={vista === "formule" ? "Quale formula analizzare" : "Quale esercizio risolvere"}
            />
            <button className="bottone" disabled={!richiesta.trim()}>
              Scegli
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
