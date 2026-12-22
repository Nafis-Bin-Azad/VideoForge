# Higgsfield in VideoForge

VideoForge starts with local generation. Selecting Higgsfield on a shot only sets a preference. A separate approval sends one text prompt for an image or a video. No reference images, account files or project bundles are uploaded by this adapter.

## What to check before approval

1. Use the official Higgsfield CLI with an authorized account. The Windows adapter looks for the native executable bundled in `@higgsfield/cli` under the standard per-user npm directory or `higgsfield.exe` on PATH. It bypasses command scripts and never runs a bare `hf`, which could select Hugging Face.
2. Select a single unlocked shot. Choose the exact `job_set_type` of a text model listed by the CLI. The adapter uses the provider defaults for duration, resolution and aspect ratio. A model requiring an image or additional inputs can fail.
3. Check the complete text. It includes the visual style, character bible and the shot prompt, falling back to the narration line if the shot has no prompt. Remove private details first. The pricing request already shares that text with Higgsfield. Other local processes with appropriate access may also see CLI arguments.
4. Choose the highest quote you accept for this one submission. A zero cap allows only an explicit zero quote. This check compares a live quote against your limit. The provider controls the final charge. VideoForge does not reconcile account transactions. A project can have a total credit limit in the Look tab. It counts the approved limits of earlier requests, not the actual charges.

## Request and recovery

The studio endpoint is `POST /api/studio/projects/{pid}/higgsfield`. Its body must contain the current `revision`, one shot ID in `target`, the exact `prompt`, a `model` ID, `action` of `images` or `video`, numeric `max_credits` and explicit boolean `approved` set to true. Treat every POST as a potential charge. Never retry a POST automatically.

The worker checks the model ID and media type, then calls `generate cost`. Missing, invalid, negative or excessive prices stop the job. When both credit fields exist the larger one governs. The worker uses the same generation arguments for pricing and creation. No subscription name or past transaction skips pricing.

Before calling `generate create`, VideoForge writes a persistent `.submitted` marker beside the intended job output. Only one create attempt can claim that filename. The worker waits up to 30 minutes for provider completion. An interruption, timeout or download failure can occur after billing. **Check the provider's history before starting a new job.** A new request gets a new destination. Keep the original marker in place.

The adapter accepts a single completed result over HTTPS from Higgsfield or the specific CDN distribution seen in legacy jobs. It refuses redirects. Images must fit 64 MiB and 64 million pixels, and videos must fit 512 MiB. Pillow decodes supported stills to PNG. FFprobe verifies a video stream and positive duration in a QuickTime or MP4 container. Saving the validated file uses a hard link on the same volume, so use a compatible local filesystem such as NTFS.

The imported asset receipt contains the provider, model, media type, quoted credits and a validated job identifier when available. It excludes signed URLs, raw CLI output, prompt text and account data. The original cut still contains its own script and prompts. Never publish private project data inadvertently.

## Verification

Offline tests exercise the queue, approval checks, quote handling, media processing and recovery using simulated provider responses. They do not establish live authentication, model availability, delivery host compatibility or actual billing. The local package identified during setup was `@higgsfield/cli` 0.1.34. No live generation was performed for this verification.

```powershell
& backend/.venv/Scripts/python.exe -m pytest -q backend/tests/test_studio_cloud.py backend/tests/test_studio.py::test_cloud_interruption backend/tests/test_studio.py::test_price_and_once_only
```
