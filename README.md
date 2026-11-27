# applyme-pdf-agent — servizio PDF isolato

Servizio HTTP per i PDF: estrae un CV strutturato da un PDF (con OCR opzionale),
trova la foto profilo e rende un CV o una lettera in un PDF nuovo. Non ha
sessione utente, non ha chiavi di database e non chiama nessun LLM: riceve bytes,
restituisce dati strutturati o un PDF nuovo. Nessun contenuto di CV viene
scritto nei log. Nessuna API a pagamento, nessun MCP locale.

Questo repository nasce come estrazione con storia completa del sottomodulo
`PDF_Agent/` di [ApplyMe](https://github.com/Lexy0825/ApplyMe). È autonomo: si
può usare in qualsiasi progetto, come servizio HTTP o come libreria, senza
tirare dentro il resto di ApplyMe. Licenza MIT (vedi `LICENSE`).

## Usarlo in un altro progetto

Come servizio (consigliato, è il contratto che ApplyMe usa):

```bash
python -m pip install -e ".[dev]"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Come dipendenza Git, senza pubblicare su PyPI:

```bash
pip install "git+https://github.com/Lexy0825/applyme-pdf-agent.git@v0.1.0"
```

Nel secondo caso si importano direttamente `app.extract`, `app.render`,
`app.photo`, `app.sanitize`; nessuna di queste funzioni richiede una sessione
utente o un database.

## Requisiti

- **Python 3.12** (`requires-python = ">=3.12,<3.13"`). Se sulla macchina manca,
  se ne scarica uno gestito senza privilegi con `uv python install 3.12`.
- Windows, macOS o Linux. I comandi sotto sono in forma Windows: su Unix
  sostituire `.venv/Scripts/python.exe` con `.venv/bin/python`.

## Ambiente riproducibile (comandi esatti)

Tutti i comandi si eseguono **nella radice di questo repository**. Il venv può
stare anche fuori dal repo: qui è indicato `.venv` solo per semplicità.

```bash
# 1. interprete 3.12 e venv
uv python install 3.12                      # solo se 3.12 non è già installato
PY312="$(uv python find 3.12)"              # oppure: py -3.12 / python3.12
"$PY312" -m venv .venv
.venv/Scripts/python.exe -m pip install --upgrade pip

# 2. dipendenze del servizio + strumenti di verifica (pytest, httpx, ruff)
.venv/Scripts/python.exe -m pip install -e ".[dev]"

# 3. solo se serve l'OCR (richiesto dal test OCR end-to-end)
.venv/Scripts/python.exe -m pip install -e ".[dev,ocr]"

# 4. opzionale, NON funzionante su Windows senza runtime GTK (vedi sotto)
.venv/Scripts/python.exe -m pip install -e ".[weasyprint]"
```

### Quale extra serve per quale controllo

| Controllo | Extra necessari |
| --- | --- |
| `ruff check`, `ruff format --check`, test del contratto e del renderer | `dev` |
| Test end-to-end OCR su PDF senza text layer (`tests/test_ocr.py`) | `dev` + `ocr` |
| Tentativo di usare WeasyPrint come renderer | `dev` + `weasyprint` + runtime GTK di sistema |

Senza `ocr` la suite **passa** e il test OCR viene riportato come **skip
esplicito** (`extra [ocr] non installato`), non come successo silenzioso.

## Comandi di verifica

```bash
.venv/Scripts/python.exe -m ruff check app tests scripts
.venv/Scripts/python.exe -m ruff format --check app tests scripts
.venv/Scripts/python.exe -m pytest tests -q -rs
```

Prova end-to-end (serve un servizio in esecuzione):

```bash
# terminale 1
PDF_AGENT_TOKEN=dev-token PDF_AGENT_OCR_ENABLED=1 \
  .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765

# terminale 2, dalla stessa cartella
.venv/Scripts/python.exe scripts/contract_check.py http://127.0.0.1:8765 dev-token
.venv/Scripts/python.exe scripts/renderer_probe.py
```

`scripts/contract_check.py` usa il client del backend
(`backend/app/pdf_agent.py`), quindi verifica il contratto con lo stesso codice
che girerà in produzione. Se `/health` dichiara `ocr: true` esegue anche il
passo OCR su un PDF image-only.

## Contratto

| Metodo | Path | Corpo | Risposta |
| --- | --- | --- | --- |
| GET | `/health` | — | `{"status": "ok", "version": "0.1.0", "ocr": true}` |
| POST | `/v1/extract` | multipart `file`, `language` opzionale | `{"document", "provenance", "warnings", "pages", "ocr_used"}` |
| POST | `/v1/photo` | multipart `file` | `{"photo": "data:image/jpeg;base64,..."}` oppure `{"photo": null}` |
| POST | `/v1/render` | JSON `{"content": {...}, "template": "classic"}` | `application/pdf` |

Errori: `{"error": {"code", "message", "details", "request_id"}}` con codici
stabili (`unauthorized`, `validation_error`, `payload_too_large`,
`renderer_unavailable`, `render_failed`). Autenticazione: `Authorization: Bearer
<PDF_AGENT_TOKEN>`; con token vuoto il controllo è disattivato (solo loopback).

## Cosa fa

1. **Sanitize** (pikepdf): rifiuta non-PDF, file vuoti, cifrati, oltre
   `max_bytes`, oltre `max_pages`; rimuove `/OpenAction`, `/AA`, `/JavaScript`,
   `/Names` e le azioni di pagina. Il file caricato non viene mai modificato né
   scritto su disco.
2. **Estrazione** (pdfplumber): legge il text layer e taglia il CV in sezioni
   (IT/EN), poi riempie uno schema normalizzato in stile JSON Resume. Ogni valore
   porta `reference` (`p.2 §ESPERIENZA`), `method` e `confidence`. Il testo
   integrale resta in `document.text`: nulla viene perso se un'euristica sbaglia.
   Se la prima pagina contiene un volto, il ritaglio quadrato viene aggiunto come
   data URL JPEG in `basics.photo` (OpenCV YuNet, nessun upload).
3. **OCR** (opzionale, RapidOCR): se una pagina non ha text layer e OCR è attivo,
   la pagina viene renderizzata a 300 dpi con pypdfium2 e letta con RapidOCR; le
   box riconosciute sono ricostruite in righe (stessa baseline, poi da sinistra a
   destra) e passano dallo stesso parser delle sezioni. Con OCR spento il servizio
   lo dichiara in `warnings` invece di restituire un CV muto.
4. **Rendering**: HTML+CSS → PDF con un documento nuovo ogni volta (l'originale
   non viene mai riscritto), poi riapertura di controllo con `pypdfium2`.

## Verificato per esecuzione

Riprodotto il **14/11/2026** creando due venv nuovi in una cartella temporanea
fuori dal repo, seguendo solo i comandi di questo README (Python 3.12.15).

| Cosa | Come | Esito |
| --- | --- | --- |
| Ambiente senza `ocr` | `pip install -e ".[dev]"` | ruff 0, format 0, `14 passed, 1 skipped` (skip: `extra [ocr] non installato`) |
| Ambiente con `ocr` | `pip install -e ".[dev,ocr]"` | rapidocr-onnxruntime 1.4.4, onnxruntime 1.32.0, opencv-python 5.0.0.93; ruff 0, format 0, `15 passed` |
| OCR end-to-end | server su 127.0.0.1 + `contract_check.py` + client del backend, PDF image-only | `ocr_used: true`, warning solo `Pagine lette via OCR: 1.`, testo `Mario Rossi` (parole separate), esperienze `Senior Backend Engineer` / `Junior Developer`, ~2.7 s per pagina; log del servizio: `"extract_ok" ... "scanned_pages": 1, "ocr_used": true` |
| Renderer attivo | `scripts/renderer_probe.py` | **xhtml2pdf 0.2.28**: PDF 3297 byte, riaperto da pypdfium2 (1 pagina), riletto da pdfplumber (413 caratteri, marker `Mario Rossi`/`Acme Srl`/`Universita di Milano` tutti presenti); log del servizio: `"render_ok" ... "engine": "xhtml2pdf"` |
| Sanitize | PDF con `/OpenAction` | contenuto attivo rimosso, warning restituito al client |
| Estrazione testo (2 pagine) | `contract_check.py` | 13 voci di provenance, nome/email/telefono/link/2 esperienze/istruzione/competenze/lingue/sezione PROGETTI |
| Log | ispezione del log del server | JSON con sole metriche (`bytes_in`, `pages`, `duration_ms`, `engine`); nessuna occorrenza di nome o email del CV |

## Non eseguibile in questo ambiente (con prova)

- **WeasyPrint** si installa (`pip install -e ".[weasyprint]"` → 70.0) ma non è
  utilizzabile su Windows senza il runtime GTK. Errore reale all'import:

  ```text
  OSError: cannot load library 'libgobject-2.0-0': error 0x7e.  Additionally,
  ctypes.util.find_library() did not manage to locate a library called 'libgobject-2.0-0'
  ```

  Perciò `PDF_AGENT_RENDERER=auto` ricade su xhtml2pdf, e forzare
  `PDF_AGENT_RENDERER=weasyprint` risponde con errore invece di degradare in
  silenzio. Non è stato provato alcun render con WeasyPrint.
- **OCR su scansioni reali**: il fixture è un PDF image-only ottenuto
  rasterizzando un PDF digitale (glifi nitidi, una colonna, italiano, 300 dpi).
  Foto storte, bassa risoluzione, più colonne e lingue miste non sono stati
  provati; a 200 dpi RapidOCR fondeva parole adiacenti (`MarioRossi`).
- **`docling`** (layout multicolonna) non è installato né provato.
- Nessuna misura di carico concorrente: i tempi indicati sono a richiesta singola.

## Configurazione

| Variabile | Default | Note |
| --- | --- | --- |
| `PDF_AGENT_TOKEN` | *(vuoto)* | Bearer condiviso con il backend |
| `PDF_AGENT_MAX_BYTES` | `8388608` | Limite di upload |
| `PDF_AGENT_MAX_PAGES` | `12` | Limite di pagine |
| `PDF_AGENT_MIN_CHARS_PER_PAGE` | `120` | Sotto questa soglia la pagina è "scansionata" |
| `PDF_AGENT_RENDERER` | `auto` | `auto` \| `weasyprint` \| `xhtml2pdf` |
| `PDF_AGENT_OCR_ENABLED` | `0` | Richiede l'extra `[ocr]` |
| `PDF_AGENT_OCR_DPI` | `300` | Risoluzione di render per l'OCR |
| `PDF_AGENT_PHOTO_ENABLED` | `1` | Ritaglio facoltativo della foto profilo |
| `PDF_AGENT_PHOTO_DPI` | `180` | Risoluzione di render per la foto |
| `PDF_AGENT_PHOTO_OFFSET` | `0.35` | Espansione del box attorno al volto |

## Struttura

```
app/            servizio (main, sanitize, extract, photo, ocr, render, schema, security, config, errors, logging)
tests/          suite pytest + pdf_builder (PDF costruiti a mano, nessuna fixture binaria)
scripts/        contract_check.py (client del backend), renderer_probe.py (backend HTML->PDF reale)
```

I PDF di test sono costruiti a mano: `tests/pdf_builder.py` genera sia un CV
digitale sia una "scansione" (pagina rasterizzata e incorporata come JPEG con
pikepdf, quindi senza text layer per costruzione).
