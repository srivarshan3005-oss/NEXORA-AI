# Local Model Setup

## Ollama (default)

1. Install Ollama for Windows from its official distribution.
2. Start the Ollama service.
3. In a terminal, pull a model suitable for the available RAM/VRAM, for example `ollama pull llama3.2`.
4. For semantic memory embeddings, optionally pull `ollama pull nomic-embed-text`.
5. Set `OLLAMA_URL`, `OLLAMA_MODEL`, and optionally `OLLAMA_EMBED_MODEL` in `.env`.
6. Restart NEXORA AI and inspect `/api/providers` and `/api/diagnostics`.

Model availability, memory use and response latency depend on the machine. The application must return a clear provider error if Ollama cannot be reached; no mock response is substituted.

## Optional OpenAI-compatible provider

An external provider is optional and disabled by default. Only enable it when you understand the provider's data handling and any possible charges. Configure the endpoint, model and key through environment settings. Never commit `.env` or paste API keys into project issues/logs.

## Embeddings

The memory layer can use model-backed embeddings when configured and available, with a lexical fallback path. A fallback is not semantic vector retrieval. PostgreSQL pgvector requires the database extension and compatible Python package; SQLite remains the default fallback.

## Website generation

Website Builder calls the configured Ollama chat model through the backend. Install/start Ollama and pull the configured model (default `llama3.2`). If Ollama is unavailable or returns invalid website JSON, the API reports an error and does not substitute a canned website. Generated files are source code and should be reviewed before export or use outside the sandboxed preview.
