"""
Scarica i modelli che leggono le formule (Pix2Text, licenza MIT) nella cartella modelli/formule.

Servono durante lo sviluppo e per creare l'installer (crea_installer.ps1 lo usa da solo):
chi installa Blueprint li trova già dentro il programma e non scarica niente.
I file già presenti e completi non vengono riscaricati.

Uso:  backend\\.venv\\Scripts\\python.exe installer\\scarica_modelli.py
"""

import sys
import urllib.request
from pathlib import Path

CARTELLA = Path(__file__).resolve().parents[1] / "modelli" / "formule"

LETTURA = "https://huggingface.co/breezedeus/pix2text-mfr-1.5/resolve/main/"
RICERCA = "https://huggingface.co/breezedeus/pix2text-mfd/resolve/main/"

# nome del file salvato -> (indirizzo, dimensione minima in byte per considerarlo completo)
FILE = {
    "mfr-encoder_model.onnx": (LETTURA + "encoder_model.onnx", 80_000_000),
    "mfr-decoder_model.onnx": (LETTURA + "decoder_model.onnx", 30_000_000),
    "mfr-tokenizer.json": (LETTURA + "tokenizer.json", 50_000),
    "mfr-tokenizer_config.json": (LETTURA + "tokenizer_config.json", 100),
    "mfr-special_tokens_map.json": (LETTURA + "special_tokens_map.json", 100),
    "mfr-preprocessor_config.json": (LETTURA + "preprocessor_config.json", 100),
    "mfr-generation_config.json": (LETTURA + "generation_config.json", 50),
    "mfr-config.json": (LETTURA + "config.json", 500),
    "mfd-v20240618.onnx": (RICERCA + "mfd-v20240618.onnx", 40_000_000),
}


def scarica() -> None:
    CARTELLA.mkdir(parents=True, exist_ok=True)
    for nome, (indirizzo, minimo) in FILE.items():
        destinazione = CARTELLA / nome
        if destinazione.exists() and destinazione.stat().st_size >= minimo:
            print(f"  già presente: {nome}")
            continue
        print(f"  scarico {nome}...", flush=True)
        provvisorio = destinazione.with_suffix(destinazione.suffix + ".parziale")
        urllib.request.urlretrieve(indirizzo, provvisorio)
        if provvisorio.stat().st_size < minimo:
            provvisorio.unlink()
            sys.exit(f"Il file {nome} scaricato è incompleto: riprova.")
        provvisorio.replace(destinazione)
    totale = sum(p.stat().st_size for p in CARTELLA.iterdir()) / 1e6
    print(f"Modelli delle formule pronti in {CARTELLA} ({totale:.0f} MB)")


if __name__ == "__main__":
    scarica()
