# Models and engines

Open **Models** in the studio to see what is ready, how fast it is on this computer, and what its licence allows. The same list in PowerShell:

```powershell
.\videoforge.cmd models list
```

## The two engines

| | Wan2GP | ComfyUI |
| --- | --- | --- |
| Used for | FLUX.2 Klein 4B, Z-Image, LTX-2.3, Qwen3-TTS, ACE-Step | FLUX 3 Image Klein, LTX 2.5, MiniMax H3 |
| Where | Your existing Wan2GP installation, which stays unchanged | VideoForge's own copy in `C:\AI\VideoForgeStudio\engines\ComfyUI` |
| Runs | Only during a job | Only during a job, on this computer only, in offline mode and without custom nodes |

Kokoro makes the normal narration on the processor and needs neither engine.

**The engines never run at the same time.** The queue does one job at a time. It stops one engine and asks Ollama to free the graphics card before the other starts. If the card gets hotter than 87 °C, the studio pauses and goes on below 78 °C.

ComfyUI is optional. Without it, pictures and clips use Wan2GP.

## Set up the ComfyUI engine

You do this once. You need Git, [uv](https://docs.astral.sh/uv/) and several GB for the program, plus space for the models.

1. Get the tested version, v0.49.0:

```powershell
New-Item -ItemType Directory -Force C:\AI\VideoForgeStudio\engines | Out-Null
git clone --depth 1 --branch v0.49.0 https://github.com/Comfy-Org/ComfyUI C:\AI\VideoForgeStudio\engines\ComfyUI
Set-Location C:\AI\VideoForgeStudio\engines\ComfyUI
```

2. Make its own Python 3.12 environment. The folder has to be called `.venv`.

```powershell
uv venv --python 3.12 .venv
```

3. Install PyTorch for NVIDIA cards **first**, then the rest. In the other order you may get a version without graphics card support.

```powershell
uv pip install --python .venv\Scripts\python.exe torch==2.14.0 torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

4. Check that it sees the card. The last word must be `True`.

```powershell
.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

5. Go back to the VideoForge folder and look at the models. You do not start ComfyUI yourself. VideoForge does that.

```powershell
.\videoforge.cmd models list
```

6. Add the model files. VideoForge can download FLUX 3 Image Klein after the owner accepts its licence, in **Models** or with `models install flux3_klein --accept-license`. It cannot download LTX 2.5 or MiniMax H3. `models show ltx25` shows the size, and the [file names](#files-you-add-yourself) are below.

Do not update this copy casually. VideoForge was tested with v0.49.0. To keep it elsewhere, set `VIDEOFORGE_COMFY` to its folder before you start the studio.

## The models

Memory is what a normal job needs on the graphics card. "Get it" says whether VideoForge can download the files.

| Id | Name | Use it for | Size | Memory | Get it |
| --- | --- | --- | --- | --- | --- |
| **Pictures** | | | | | |
| `flux2_klein_4b` | FLUX.2 Klein 4B | Most illustrations. Keeps a character like its sheet, up to 4 reference pictures. | 4.4 GB | 10 GB | Wan2GP |
| `flux3_klein` | FLUX 3 Image Klein | Thumbnails, sheets, several people, crowded scenes. Up to 10 reference pictures. | 11.0 GB | 12 GB | Download, after accepting the licence |
| `z_image` | Z-Image Turbo | Scenes without recurring characters | 6.9 GB | 10 GB | Wan2GP |
| `z_image_base` | Z-Image Base | When you must exclude things with a negative prompt. Slow. | 6.9 GB | 10 GB | Wan2GP |
| `z_image_control2_1` | Z-Image with a guide picture | Following the layout of a sketch | 10.7 GB | 12 GB | Wan2GP |
| **Clips** | | | | | |
| `ltx25` | LTX 2.5 22B | Picture to clip. Can also end on a given picture. | 38.3 GB | 15 GB | Add the files |
| `ltx2_22B_distilled_gguf_q4_k_m` | LTX-2.3 22B | Clips without LTX 2.5 | 13.0 GB | 12 GB | Wan2GP |
| `ltx2_22B_distilled_1_1` | LTX-2.3 22B 1.1 | Slower alternative | 19.4 GB | 14 GB | Wan2GP |
| `minimax_h3` | MiniMax H3 | Character movement, [where the licence applies](#minimax-h3) | 43.8 GB | 15 GB | Add the files, after accepting the licence |
| `minimax_h3_ref` | MiniMax H3 with references | Clips from character sheets, same condition | 44.4 GB | 15 GB | Add the files, after accepting the licence |
| **Sound** | | | | | |
| `kokoro` | Kokoro | Fast narration with word times | small | none | `VF_VOICE_PYTHON` |
| `qwen3_tts_customvoice` | Qwen3-TTS CustomVoice | Narration that follows a written mood | 2.9 GB | 6 GB | Download |
| `ace_step_v1_5` | ACE-Step 1.5 Turbo | Quiet background music | 3.9 GB | 8 GB | Download |

Sizes cover the files VideoForge checks. Wan2GP may need shared parts as well.

### Files you add yourself

Put these in `C:\AI\VideoForgeStudio\engines\ComfyUI\models` or in a shared folder, with exactly these names. The size must match the tested file, so a half download does not count.

| Model | Files |
| --- | --- |
| `ltx25` | `diffusion_models\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors`<br>`text_encoders\gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors`<br>`vae\ltx-2.5-video-vae-conv-bf16.safetensors` |
| `minimax_h3` | `diffusion_models\minimax_h3_fl2va_pruned_int8_convrot.safetensors`<br>`text_encoders\qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`<br>`vae\minimax_h3_video_vae_fp16.safetensors`<br>`loras\minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors` |
| `minimax_h3_ref` | The H3 text encoder and video VAE above, and:<br>`diffusion_models\minimax_h3_ref2va_pruned_int8_convrot.safetensors`<br>`vae\minimax_h3_audio_vae_fp32.safetensors`<br>`loras\minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors` |

## Times on this computer

Measured on 22 December 2026 with an RTX 5080 (16 GB) and 64 GB of memory, using **Measure speed** in VideoForge. "First" includes loading the model. The peaks include about 1 to 1.4 GB that Windows and other programs were using on the card.

| Model | Job | First | Next ones | Peak card memory | Peak PC memory | Hottest |
| --- | --- | --- | --- | --- | --- | --- |
| `flux2_klein_4b` | Picture 1344x768 | 59 s | 3.1 s | 9.0 GB | 35 GB | 53 °C |
| `flux3_klein` | Picture 1344x768 | 61 s | 3.1 s | 10.9 GB | 24 GB | 57 °C |
| `z_image` | Picture 1344x768 | 36 s | 6.7 s | 8.5 GB | 37 GB | 55 °C |
| `z_image_base` | Picture 1344x768, 30 steps | 70 s | 39 s | 9.1 GB | 38 GB | 67 °C |
| `z_image_control2_1` | Picture with a guide | 45 s | 14 s | 12.4 GB | 43 GB | 63 °C |
| `ltx25` | Clip 1024x576, 97 frames | 107 s | 16 to 24 s | 15.3 GB | 30 GB | 60 °C |
| `ltx2_22B_distilled_gguf_q4_k_m` | Clip 768x448, 97 frames | 128 s | 31 s | 5.4 GB | **64 GB** | 57 °C |
| `ltx2_22B_distilled_1_1` | Clip 768x448, 97 frames | 163 s | 34 to 38 s | 5.0 GB | **64 GB** | 55 °C |
| `minimax_h3` | Clip 896x512, 107 frames | 88 s | 58 to 59 s | 15.2 GB | 33 GB | 74 °C |
| `minimax_h3_ref` | Clip from references, 4 steps | 65 s | 36 to 40 s | 15.2 GB | 32 GB | 74 °C |
| `kokoro` | One 7.5 s line, on the processor | 11 s | 1.4 s | none | not measured | |
| `qwen3_tts_customvoice` | The same line | 89 s | 59 s | not measured | not measured | |
| `ace_step_v1_5` | 30 s of music | 36 s | 3.6 s | 4.7 GB | not measured | |

What this means:

- **LTX-2.3 almost fills the PC's memory.** Close other large programs before you use it. LTX 2.5 is faster, sharper and needs half as much, so it is the default for clips.
- **Reference pictures cost time.** FLUX 3 needs 7 to 8 seconds with a character sheet. That is the usual time in a film.
- **Qwen3-TTS needs about 8 seconds for each second of speech.** Use it for a few special lines and Kokoro for the rest.

Measure your own with **Models > Measure speed**, or:

```powershell
.\videoforge.cmd models benchmark flux2_klein_4b flux3_klein --repeats 3
```

The first run is slower because the model has to load. It is shown separately.

## Where VideoForge looks for files

| Engine | It looks in | New downloads go to |
| --- | --- | --- |
| Wan2GP | Every model folder that Wan2GP itself uses | The first folder in Wan2GP's own list |
| ComfyUI | Its own `models` folder, then the shared folders | Its own `models` folder |

The shared folder is `C:\AI\LocalVideoStudio\models`. Files there are only read, never copied or changed. For other folders, set `VIDEOFORGE_SHARED_MODELS` before you start the studio, separated by semicolons. A shared folder uses the names `diffusion_models`, `text_encoders`, `vae`, `loras` and `upscale_models`.

A stopped download continues where it ended. A finished one is checked before use. At least 5 GB must stay free.

## The model that checks pictures

After drawing, a local vision model in Ollama looks at each picture and compares it with the shot's text. `gemma4:26b` is used when it is installed, because it finds more real faults. It needs about 5 seconds a picture. Without it, a smaller vision model is used. The check misses small faults, so look at the pictures yourself.

## Licences in plain words

This is a summary, not legal advice. Read the linked text before you earn money with a film.

| Models | Licence | For your films |
| --- | --- | --- |
| FLUX.2 Klein 4B, Z-Image Turbo, Kokoro, Qwen3-TTS | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) | Commercial use is allowed. |
| Z-Image Base, Z-Image with a guide picture | Listed as Apache-2.0 | Check the page you downloaded them from. |
| ACE-Step 1.5 | [MIT](https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE) | Commercial use is allowed. |
| FLUX 3 Image Klein | [FLUX Kommunity License](https://bfl.ai/licensing) | Allowed while yearly revenue, together with affiliates, is under US$5 million. Check pictures before publishing and say that AI was used where the law asks for it. **You have to accept it first.** |
| LTX-2.3 | [LTX-2 Community License](https://github.com/Lightricks/LTX-2/blob/main/LICENSE) | Allowed under US$10 million yearly revenue. You must say that clips are AI-made. |
| LTX 2.5 | [LTX-2.x Community License](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) | The same rules as LTX-2.3. |
| MiniMax H3 | [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) | Restricted by country. See below. **You have to accept it first.** |

The page text that VideoForge writes includes an AI notice. Wan2GP and ComfyUI are programs with licences of their own.

### MiniMax H3

Its community licence does not apply in the EU, the UK, the USA or South Korea, **and films made with it may not be shown there**. A normal public YouTube video can be watched in those countries. So do not use H3 for a worldwide channel unless you have a separate licence from MiniMax.

Elsewhere it is allowed under US$20 million yearly revenue, with an AI notice.

VideoForge does not use H3 until you accept the licence. Even then the automatic choice never takes it. You choose it yourself for a film or a shot.

An assistant must never accept a licence for you.

## How the automatic choice works

A model you choose for a shot comes first, then the model of the film, then the automatic choice. Under **Look > Performance** you set the balance between speed and quality.

**Pictures**, with Balanced, High quality or Cloud hybrid:

1. A guide picture and no references: Z-Image with a guide picture.
2. Something to leave out and no references: Z-Image Base.
3. FLUX 3 Image Klein, if it is ready and its licence is accepted.
4. Otherwise FLUX.2 Klein 4B, then Z-Image Turbo.

Draft, Fast production and Low VRAM go straight to FLUX.2 Klein 4B after steps 1 and 2.

**Clips:** LTX 2.5 if it is ready, otherwise LTX-2.3. Draft, Fast production and Low VRAM start with LTX-2.3.

If the film's model cannot do one job, for example change a finished picture, another one does that single job. Each file records which model was used and why. You find it in the **Asset library**. A model chosen for a single shot is only replaced when you change its finished picture. In other cases you get a message.

## What is not supported

| Not supported | Why |
| --- | --- |
| FLUX.2 dev and FLUX.2 Klein 9B | Their licences do not allow commercial work. |
| Your own LoRA files | There is no setting for them yet. |
| ComfyUI custom nodes or your own workflows in this engine | Custom nodes can run any program, so they are switched off. |
| Sound made by video models | VideoForge keeps narration, effects and music separate, so you can edit them. Sound from a clip is not used. |
| Clips over 10 seconds | The models drift. Use several shots. |
| Copying a real person's voice | There is no such tool here. You can use your own recordings instead. |
| Two jobs at once on the card | Two large models do not fit into 16 GB. |
| Automatic cloud use when a local model fails | Paid requests always need your approval. |

If you already run a separate ComfyUI on port 8188, a shot can use a workflow of yours from `C:\AI\VideoForgeStudio\workflows\image\comfy-api.json`. This older way is only for experts. It is not the engine described here.
