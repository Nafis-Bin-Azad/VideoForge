# Local LLM setup for this PC

Recommended default local coding model for VideoForge:
- `qwen3:14b`

Why:
- best practical coding/reasoning balance for RTX 5080 16 GB VRAM and 64 GB RAM
- strong instruction following
- fits well in this hardware tier through Ollama
- good default for routine local code assistance while Codex GPT-5.4 remains the main planner/reviewer

Fallbacks:
- `qwen3:8b` for faster utility tasks
- `gemma3:12b` if Qwen is unavailable

Operational policy:
- use Codex GPT-5.4 for planning, architecture, review, story generation, prompt refinement, and retry diagnosis
- use local Ollama models for routine coding support and lighter transforms
