"""The one list of generation models. UI, command line, API, MCP and the queue all read it."""
from dataclasses import dataclass, field

HF="https://huggingface.co/"
APACHE=dict(name="Apache-2.0",commercial="Allowed",url="https://www.apache.org/licenses/LICENSE-2.0")
FLUX3=dict(name="FLUX Kommunity License 1.0",url="https://bfl.ai/licensing",
           commercial="Allowed while yearly revenue, together with affiliates, is under US$5 million. "
                      "Check pictures before publishing and disclose AI use where the law asks for it.")
LTX23=dict(name="LTX-2 Community License",url="https://github.com/Lightricks/LTX-2/blob/main/LICENSE",
           commercial="Allowed under US$10 million yearly revenue. Clips must be disclosed as AI-made.")
LTX25=dict(name="LTX-2.x Community License",url="https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x",
           commercial="Allowed under US$10 million yearly revenue. Clips must be disclosed as AI-made.")
H3=dict(name="MiniMax H3 Community License",url=HF+"MiniMaxAI/MiniMax-H3/blob/main/LICENSE",
        commercial="Not licensed in the EU, the UK, the USA or South Korea, and results may not be shown there. "
                   "Elsewhere allowed under US$20 million yearly revenue with AI disclosure.")


@dataclass(frozen=True)
class File:
    name: str          # path below the engine's model folder
    bytes: int
    repo: str = ""     # empty: VideoForge cannot download it, it has to be installed already
    source: str = ""   # path inside the repo, when different from name
    sha256: str = ""


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    version: str
    kind: str                       # image, video, voice, music
    engine: str                     # wan2gp, comfyui, kokoro
    license: dict
    capabilities: tuple
    files: tuple = ()
    quantization: str = ""
    vram_gib: float = 0             # what a normal job needs on the card, including offloading
    sizes: tuple = ()
    steps: int = 0
    max_refs: int = 0
    max_seconds: float = 0
    negative: bool = False
    gate: bool = False              # the owner has to accept the licence before install or use
    variants: tuple = ()
    best_for: str = ""
    settings: dict = field(default_factory=dict)


STILLS=("768x432","1024x576","1344x768","1536x864","1920x1088")
MODELS=[
    Model("flux2_klein_4b","FLUX.2 Klein 4B","FLUX.2","image","wan2gp",APACHE,
          ("text to image","edit","references","several references","batch"),
          (File("flux-2-klein-4b_quanto_bf16_int8.safetensors",4072546826,"DeepBeepMeep/Flux2"),
           File("flux2_vae.safetensors",336211292)),
          "INT8",10,STILLS,4,4,best_for="Most illustrations. Fast, and keeps a character like the reference sheet.",
          variants=("INT8 (installed)","BF16")),
    Model("z_image","Z-Image Turbo","1.0","image","wan2gp",APACHE,("text to image","batch"),
          (File("ZImageTurbo_quanto_bf16_int8.safetensors",6886911511),),"INT8",10,STILLS,8,
          best_for="Scenes without recurring characters."),
    Model("z_image_base","Z-Image Base","1.0","image","wan2gp",dict(APACHE,name="Apache-2.0 (check the source page)"),
          ("text to image","negative prompt","batch"),(File("ZImageBase_quanto_bf16_int8.safetensors",6886911519),),
          "INT8",10,STILLS,30,negative=True,best_for="When a negative prompt is needed. Slow."),
    Model("z_image_control2_1","Z-Image with a guide picture","2.1","image","wan2gp",dict(APACHE,name="Apache-2.0 (check the source page)"),
          ("follow a guide picture",),(File("Z-Image-Turbo-Fun-Controlnet-Union2.1_quanto_bf16_int8.safetensors",3765209401),
                                      File("ZImageTurbo_quanto_bf16_int8.safetensors",6886911511)),
          "INT8",12,STILLS,9,max_refs=1,best_for="Copying the layout of a sketch."),
    Model("flux3_klein","FLUX 3 Image Klein","FLUX 3, 5.6B distilled","image","comfyui",FLUX3,
          ("text to image","edit","references","several references","batch","long descriptions"),
          (File("diffusion_models/flux3-image-klein-int8-convrot.safetensors",5827874779,"DeepBeepMeep/Flux3",
                "flux3_image_klein_sd_int8_convrot.safetensors","847d8933548afd93df4af2cac2498e70891bf28d9dae06d695f536992e168fe2"),
           File("text_encoders/qwen3vl_4b_int8_convrot.safetensors",4858559240,"DeepBeepMeep/Flux3",
                "Qwen3-VL-4B-Instruct/qwen3vl_4b_int8_convrot.safetensors","32de113cbf8282b02cbff0794b637b9d6676da09314a1db5a30bcea9bf4ee01c"),
           File("vae/flux2-vae.safetensors",336211292,"DeepBeepMeep/Flux3","flux3/flux2-vae.safetensors",
                "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3")),
          "INT8 ConvRot",12,(*STILLS,"2048x1152"),16,10,gate=True,variants=("INT8 ConvRot","NVFP4","BF16"),
          best_for="Thumbnails, character sheets, several people and crowded scenes."),
    Model("ltx2_22B_distilled_gguf_q4_k_m","LTX-2.3 22B","2.3 distilled","video","wan2gp",LTX23,
          ("picture to video","text to video","camera moves"),
          (File("ltx-2.3-22b-distilled-Q4_K_M_light.gguf",12971904032),),"GGUF Q4_K_M",12,("768x448",),8,
          max_seconds=10,variants=("GGUF Q4_K_M","INT8"),best_for="Clips when LTX 2.5 is not available."),
    Model("ltx2_22B_distilled_1_1","LTX-2.3 22B 1.1","2.3 distilled 1.1","video","wan2gp",LTX23,
          ("picture to video","text to video","camera moves"),
          (File("ltx-2.3-22b-distilled-1.1_diffusion_model_quanto_bf16_int8.safetensors",19447662615),),"INT8",14,("768x448",),8,
          max_seconds=10,best_for="A slower alternative to the Q4 version."),
    Model("ltx25","LTX 2.5 22B","2.5 distilled","video","comfyui",LTX25,
          ("picture to video","text to video","first and last frame","camera moves"),
          (File("diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",21504034224),
           File("text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",15372969374),
           File("vae/ltx-2.5-video-vae-conv-bf16.safetensors",1452269922)),
          "INT8 ConvRot",15,("1024x576","832x480","1280x704"),8,max_seconds=10,negative=True,
          best_for="Picture to video. The licence allows worldwide use."),
    Model("minimax_h3","MiniMax H3","H3 Base, first and last frame","video","comfyui",H3,
          ("picture to video","text to video","first and last frame","character movement","camera moves"),
          (File("diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",20970379616),
           File("text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",15687142551),
           File("vae/minimax_h3_video_vae_fp16.safetensors",5207808496),
           File("loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",1956193000)),
          "pruned INT8 ConvRot",15,("896x512","1344x768"),8,max_seconds=10,gate=True,
          variants=("pruned INT8 ConvRot","W6A8","GGUF Q4_K"),best_for="Character movement, where its licence applies."),
    Model("minimax_h3_ref","MiniMax H3 with references","H3 Base, reference to video","video","comfyui",H3,
          ("references","several references","text to video","character movement"),
          (File("diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",20970379616),
           File("text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",15687142551),
           File("vae/minimax_h3_video_vae_fp16.safetensors",5207808496),File("vae/minimax_h3_audio_vae_fp32.safetensors",605254808),
           File("loras/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors",1956193000)),
          "pruned INT8 ConvRot",15,("896x512","1344x768"),4,max_refs=9,max_seconds=10,gate=True,
          best_for="Clips made from character sheets, where its licence applies."),
    Model("kokoro","Kokoro","82M","voice","kokoro",APACHE,("narration","word times","speed"),(),"FP32",0,
          best_for="Fast narration on the processor."),
    Model("qwen3_tts_customvoice","Qwen3-TTS CustomVoice","12Hz 1.7B","voice","wan2gp",APACHE,("narration","delivery instructions"),
          (File("qwen3_tts_12hz_1b7_customvoice_quanto_bf16_int8.safetensors",2252638200,"DeepBeepMeep/TTS",sha256="692786a6d3abebb69ef9f6665d04ad476657f78f0f77ffaacda5a5878364739e"),
           File("qwen3_tts_tokenizer_12hz/qwen3_tts_tokenizer_12hz.safetensors",682293092,"DeepBeepMeep/TTS",sha256="836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258"),
           *(File("qwen3_tts_tokenizer_12hz/"+n,b,"DeepBeepMeep/TTS") for n,b in (("codec_config_20260123.json",981),("config.json",2336),("configuration.json",76),("preprocessor_config.json",234))),
           *(File("qwen3_tts_text_tokenizer/"+n,b,"DeepBeepMeep/TTS") for n,b in (("merges.txt",1671839),("preprocessor_config.json",127),("tokenizer_config.json",7344),("vocab.json",2776833)))),
          "INT8",6,best_for="Narration that follows a written mood."),
    Model("ace_step_v1_5","ACE-Step 1.5 Turbo","1.5 2B","music","wan2gp",dict(name="MIT",commercial="Allowed",url="https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE"),
          ("instrumental music",),
          (File("ace_step_v1_5_transformer_quanto_bf16_int8.safetensors",2397844186,"DeepBeepMeep/TTS",sha256="94d7567d10380bc25bd1d049c7c19937448475b2d15d6ba2017f39a1bfb7c905"),
           File("ace_step15/ace_step_v1_5_audio_vae_bf16.safetensors",337431388,"DeepBeepMeep/TTS",sha256="da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0"),
           File("ace_step15/silence_latent.pt",3841215,"DeepBeepMeep/TTS",sha256="a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b"),
           File("Qwen3-Embedding-0.6B/model.safetensors",1191586416,"DeepBeepMeep/TTS",sha256="0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"),
           *(File("Qwen3-Embedding-0.6B/"+n,b,"DeepBeepMeep/TTS") for n,b in (("config.json",1359),("special_tokens_map.json",613),("tokenizer.json",11423705),("tokenizer_config.json",5404)))),
          "INT8",8,max_seconds=240,best_for="Quiet background music."),
]
BY_ID={m.id:m for m in MODELS}
AUTO="auto"

# One table instead of scattered special cases. "steps" and "size" only apply where a model offers a choice.
PRESETS={
    "draft":dict(name="Draft",note="Quick storyboard and concepts",image="flux2_klein_4b",video="ltx2_22B_distilled_gguf_q4_k_m",
                 size="1024x576",review=False,animation="light"),
    "fast":dict(name="Fast production",note="Most pictures per hour",image="flux2_klein_4b",video="ltx2_22B_distilled_gguf_q4_k_m",
                size="1344x768",review=False,animation="light"),
    "balanced":dict(name="Balanced",note="Recommended for everyday films",image=AUTO,video=AUTO,size="1344x768",review=True,animation="balanced"),
    "high":dict(name="High quality",note="Best pictures and important animation",image=AUTO,video=AUTO,size="1536x864",review=True,animation="rich"),
    "low_vram":dict(name="Low VRAM",note="Slower, but safest with little graphics memory",image="flux2_klein_4b",
                    video="ltx2_22B_distilled_gguf_q4_k_m",size="1024x576",review=True,animation="light"),
    "cloud_hybrid":dict(name="Cloud hybrid",note="Local, and you approve single shots for Higgsfield",image=AUTO,video=AUTO,
                        size="1344x768",review=True,animation="balanced"),
}


def known(kind,value):
    """Validate a model choice from a project, a shot or a request."""
    if value in ("",AUTO) or value in BY_ID and BY_ID[value].kind==kind:
        return value
    raise ValueError(f"Unknown {kind} model. Choose one of: "+", ".join(m.id for m in MODELS if m.kind==kind))


def choose(kind,wanted="",*,usable,refs=0,people=0,important=False,crowded=False,guide=False,negative=False,preset="balanced",free_gib=16.0):
    """Pick a model. An explicit choice always wins. Returns (model id, reason).
    usable holds the ids that are installed and, where needed, whose licence was accepted."""
    if wanted and wanted!=AUTO:
        known(kind,wanted)
        if wanted not in usable:
            raise ValueError(f"{BY_ID[wanted].name} is not ready. Install it or accept its licence in Models.")
        return wanted,"Your choice"
    fixed=PRESETS[preset][kind]
    fits=lambda m:m in usable and BY_ID[m].vram_gib<=free_gib+.5  # noqa: E731
    if kind=="image":
        if guide and not refs and fits("z_image_control2_1"):
            return "z_image_control2_1","Follows the guide picture"
        if negative and not refs and fits("z_image_base"):
            return "z_image_base","The only model here with a negative prompt"
        if fixed==AUTO and fits("flux3_klein"):
            # Measured on an RTX 5080: as fast as Klein 4B, with better people, light and composition.
            return "flux3_klein",("Important picture" if important else "Several characters in one picture" if people>2 or refs>2
                                  else "Complex scene" if crowded else "Best picture quality, and as fast as the others")
        order=("flux2_klein_4b","flux3_klein") if refs else (fixed,"flux2_klein_4b","z_image","flux3_klein")
        reason="Fast, and keeps the characters" if refs else "Fast enough for ordinary pictures"
    else:
        order=(fixed,"ltx25","ltx2_22B_distilled_gguf_q4_k_m","ltx2_22B_distilled_1_1")
        reason="Best installed model for clips with a worldwide licence"
    for model in order:
        if model in BY_ID and fits(model):
            return model,reason
    for model in order:
        if model in usable:
            return model,"The only installed model that can do this"
    raise ValueError(f"No {kind} model is installed. Open Models to install one.")
