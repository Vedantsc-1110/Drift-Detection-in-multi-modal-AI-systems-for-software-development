# Configuration

Use Python 3.11 and Git. Create a fresh environment and install the direct
dependency pins, including the spaCy release wheel. Chromium is installed
separately for browser tests.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m playwright install chromium
```

On PowerShell, activate with `\.venv\Scripts\Activate.ps1`. The Python runtime
reads process environment variables. On Bash or Zsh, copy `.env.example` to
`.env`, fill only the values needed for the run, and load the file with
`set -a; source .env; set +a`. Quote values containing spaces. In PowerShell,
assign variables with `$env:VARIABLE = 'value'`. Keep populated environment
files and cached sources outside version control.

| Setting | Use |
| --- | --- |
| `OFBIZ_ROOT` | External Apache OFBiz 24.09.07 checkout. |
| `GROQ_API_KEY`, `GROQ_MODEL` | Optional Groq inference and model choice. The default model is `llama-3.3-70b-versatile`. |
| `OLLAMA_MODEL`, `OLLAMA_HOST` | Exact locally installed model tag and Ollama address. The default server is loopback port 11434. |
| `GROQ_TIMEOUT_SECONDS`, `OLLAMA_TIMEOUT_SECONDS` | Per-request timeout defaults of 30 and 120 seconds. |
| `LLM_MAX_ATTEMPTS` | Provider attempt limit, default 2. |
| `SEC_USER_AGENT` | Project or organization name followed by a real monitored contact email. |
| `CUAD_SOURCE_JSON` | Local pinned CUAD archive for the opt-in upstream tests. |
| `RUN_BROWSER_TESTS`, `PLAYWRIGHT_CHANNEL` | Opt in with `RUN_BROWSER_TESTS=1`. Use `chromium`, `chrome`, or `msedge`. |
| `RUN_PUBLIC_SOURCE_TESTS`, `PUBLIC_SOURCE_CACHE` | Opt in to public-source checks and specify their optional cache location. |

Blank model settings keep the offline demo independent of providers. The
Groq-first router can fall back to Ollama. When only Ollama is configured,
requests go to the local server.

## Ollama

Install Ollama, start its service, and choose a Qwen tag that fits the local
machine. Pull that exact tag, verify it with `ollama ls`, then set
`OLLAMA_MODEL` to the installed tag. On a headless installation, run
`ollama serve` in a separate terminal. Keep `OLLAMA_HOST` on loopback for a
local-only workflow. [Ollama CLI reference](https://docs.ollama.com/cli)

## Groq

Create an API key in the Groq console, export it as `GROQ_API_KEY`, and verify
that the configured model is available to the account. Semantic extraction
sends input text to the configured provider. Use the synthetic corpus for
external experiments unless you have permission to submit other documents.
[Groq quickstart](https://console.groq.com/docs/quickstart) ·
[Supported models](https://console.groq.com/docs/models)

## SEC EDGAR

Export `SEC_USER_AGENT` with your project and monitored contact. Choose an
explicit filing cutoff and reuse the cache for reproducible extraction. The
public filing client uses SEC archive URLs and a bounded request rate.
[SEC fair-access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

```bash
python scripts/extract_public_corpora.py edgar --as-of 2025-12-31 \
  --cache-dir .cache/public-corpora --out outputs/canonical
```

The [public corpora guide](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/public-corpora.md) covers CUAD and SEC source
provenance, caches, and diagnostics.
