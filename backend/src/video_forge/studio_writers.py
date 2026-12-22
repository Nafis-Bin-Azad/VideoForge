"""Who writes the text. Local Ollama by default, then optional frontier APIs or an assistant CLI."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import httpx

from video_forge import studio_settings as settings
from video_forge.config import BACKEND_DIR

OLLAMA="http://127.0.0.1:11434"
NAMES={"ollama":"Ollama","claude":"Claude Code","codex":"Codex","openrouter":"OpenRouter","gemini":"Gemini","groq":"Groq"}
FRONTIER=("openrouter","gemini","groq")
HIDDEN=getattr(subprocess,"CREATE_NO_WINDOW",0)
AGENT=BACKEND_DIR/"scripts"/"studio_agent.py"


def model():
    return os.environ.get("VF_OLLAMA_MODEL") or settings.load().get("ollama_model") or "qwen3:14b"


def installed():
    return [m["name"] for m in ollama_json("/api/tags").get("models",[])]


def sees(name):
    """True when this Ollama model can look at pictures."""
    if not name:
        return False
    try:
        data=httpx.post(OLLAMA+"/api/show",json={"name":name},timeout=8,trust_env=False).raise_for_status().json()
    except (httpx.HTTPError,ValueError):
        return False
    return "vision" in (data.get("capabilities") or [])


def vision_model():
    """Picture checks need a model that can see. The writer is used when it can."""
    chosen=os.environ.get("VF_OLLAMA_VISION") or settings.load().get("vision_model")
    names=installed()
    if chosen:
        return chosen
    # Measured on real pictures of a film: this one finds the faults that smaller models approve, in about 5 s a picture.
    best=next((n for n in names if n.startswith("gemma4:26b")),None)
    if best and sees(best):
        return best
    writer=model()
    if writer in names and sees(writer):
        return writer
    seers=[m for m in ollama_json("/api/tags").get("models",[]) if sees(m.get("name",""))]
    if seers:
        return min(seers,key=lambda m:m.get("size") or 0)["name"]
    return writer


def parse(text):
    """The first JSON object in a reply. Assistants like to add fences and pleasantries."""
    decoder=json.JSONDecoder()
    for at in (m.start() for m in re.finditer(r"\{",text)):
        try:
            value,_=decoder.raw_decode(text,at)
        except ValueError:
            continue
        if isinstance(value,dict):
            return value
    raise ValueError("The writer did not return readable JSON")


def spoken(text):
    """The answer without the model's private reasoning. A draft inside it must never pass as the answer."""
    text=re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>","",text or "",flags=re.S|re.I)
    # Some servers cut off the opening mark, and a reply that ran out of room never closes it.
    text=re.split(r"</think(?:ing)?>",text,flags=re.I)[-1]
    return re.split(r"<think(?:ing)?>",text,flags=re.I)[0]


def fits(value,schema):
    kind=schema.get("type")
    if kind=="object":
        return isinstance(value,dict) and all(k in value for k in schema.get("required",[])) and all(
            fits(value[k],s) for k,s in schema.get("properties",{}).items() if k in value)
    if kind=="array":
        return isinstance(value,list) and all(fits(v,schema.get("items",{})) for v in value)
    if kind in ("integer","number"):
        return isinstance(value,(int,float) if kind=="number" else int) and not isinstance(value,bool)
    return isinstance(value,{"string":str,"boolean":bool}.get(kind,object))


def ollama_json(path):
    try:
        return httpx.get(OLLAMA+path,timeout=2,trust_env=False).raise_for_status().json()
    except (httpx.HTTPError,ValueError):
        return {}


def gpu_note():
    models=installed()
    if not models:
        return "Ollama is not answering. Start it to write and check locally."
    if model() not in models:
        return f"{model()} is missing. Pull it or choose an installed model in Settings."
    running=next((m for m in ollama_json("/api/ps").get("models",[]) if m.get("name")==model()),None)
    if running and not running.get("size_vram"):
        return "Ollama is running on the processor. The graphics card is not being used, so writing will be slow."
    if not any(sees(name) for name in models):
        return "No installed Ollama model can check pictures. Pull a vision model or choose one in Settings."
    return ""


def local(prompt,schema,images=None,temperature=.7,think=None):
    thinking=bool(images is None) if think is None else bool(think)
    chosen=vision_model() if images else model()
    if images and not sees(chosen):
        raise ValueError(f"{chosen} cannot look at pictures. Choose a vision model in Settings.")
    data={"model":chosen,"stream":False,"think":thinking,"keep_alive":"90s","format":schema,
          "options":{"temperature":temperature,"num_ctx":16384,"num_predict":8000 if thinking else 6000},
          "messages":[{"role":"user","content":prompt,**({"images":images} if images else {})}]}
    for wait in (3,10,None):
        try:
            result=httpx.post(OLLAMA+"/api/chat",json=data,timeout=httpx.Timeout(900,connect=5),trust_env=False)
            if result.is_success:
                message=result.json().get("message") or {}
                try:
                    return parse(spoken(message.get("content")))
                except ValueError:
                    if thinking:
                        data["think"]=False
                        thinking=False
                        continue
                    raise
            if result.status_code==404:
                raise ValueError(f"Ollama does not have {chosen}. Pull it or choose another model in Settings.")
            if thinking and result.status_code>=400:
                data["think"]=False
                thinking=False
                continue
            if result.status_code>=400:
                raise ValueError("Ollama could not finish: "+(result.text or "no output")[:200])
        except httpx.ReadTimeout:
            raise ValueError("Ollama took longer than 15 minutes. Check that it is using the graphics card.") from None
        except httpx.HTTPError:
            pass
        # The model may be loading or handing memory back to an image job.
        if wait:
            time.sleep(wait)
    raise ValueError("Ollama is not answering. Start it, then try again.")


def binary(name):
    """Installed assistant executable. VF_CLAUDE or VF_CODEX overrides the search."""
    chosen=os.environ.get("VF_"+name.upper()) or shutil.which(name)
    if chosen and Path(chosen).suffix.lower()==".cmd" and name=="claude":
        real=Path(chosen).parent/"node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        chosen=str(real) if real.is_file() else chosen
    if not chosen and name=="codex":
        # The Codex desktop app ships the CLI without adding it to PATH.
        home=Path(os.environ.get("LOCALAPPDATA","."))/"OpenAI/Codex/bin"
        chosen=max([*home.glob("codex.exe"),*home.glob("*/codex.exe")],key=lambda p:p.stat().st_mtime,default=None)
    return str(chosen) if chosen and Path(chosen).is_file() else ""


def clean_env():
    """Assistants use their own saved sign-in. Keys and tokens in this process are not passed on."""
    keep={"CLAUDE_CONFIG_DIR","CODEX_HOME"}
    secret=re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|^(CLAUDE|ANTHROPIC|OPENAI|CODEX|VIDEOFORGE|ATF|VF)",re.I)
    return {k:v for k,v in os.environ.items() if k.upper() in keep or not secret.search(k)}


def command(name,path,folder):
    if name=="claude":
        return [path,"-p","--output-format","json","--tools","","--strict-mcp-config","--setting-sources","project",
                "--disable-slash-commands","--no-session-persistence","--no-chrome","--permission-mode","dontAsk",
                "--system-prompt","You write scripts for illustrated films. Answer with one JSON object and nothing else."]
    off=("shell_tool","unified_exec","apps","plugins","hooks","browser_use","computer_use","image_generation","multi_agent")
    return [path,"exec","--sandbox","read-only","--skip-git-repo-check","--ephemeral","--ignore-user-config",
            "--ignore-rules","--color","never","-c","web_search=disabled",*[a for f in off for a in ("--disable",f)],
            "-C",folder,"-o",str(Path(folder)/"answer.txt"),"-"]


def explain(name,text):
    label=NAMES[name]
    if re.search(r"log ?in|logged ?out|not logged|sign ?in|unauthori[sz]ed|authenticat|invalid api key|\b401\b",text,re.I):
        return f"{label} is not signed in. Open it once in a terminal and sign in, or choose Ollama."
    if re.search(r"limit|quota|credit|\b429\b|overloaded",text,re.I):
        return f"{label} has reached its usage limit. Try later or choose Ollama."
    return f"{label} could not finish: {' '.join(text.split())[-200:] or 'no output'}"


def assistant(name,prompt,schema,timeout=420):
    """One question to an installed CLI, in an empty folder with every tool switched off."""
    path=binary(name)
    if not path:
        raise ValueError(f"{NAMES[name]} is not installed. Choose Ollama in the project settings.")
    ask_for=(f"{prompt}\n\nDo not use tools, files or the web. Reply with one JSON object that matches this JSON schema, "
             f"without commentary:\n{json.dumps(schema)}")
    with TemporaryDirectory(prefix="videoforge-",ignore_cleanup_errors=True) as folder:
        proc=subprocess.Popen(command(name,path,folder),cwd=folder,env=clean_env(),stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=HIDDEN)
        try:
            out,err=proc.communicate(ask_for.encode("utf8"),timeout=timeout)
        except subprocess.TimeoutExpired:
            import psutil
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
            proc.kill()
            proc.communicate()
            raise ValueError(f"{NAMES[name]} did not answer within {timeout//60} minutes") from None
        text,err=out.decode("utf8","replace"),err.decode("utf8","replace")
        failed=proc.returncode!=0
        if name=="claude":
            try:
                reply=json.loads(text)
                text=str(reply.get("result",""))
                failed=failed or bool(reply.get("is_error"))
            except (ValueError,AttributeError):
                failed=True
        else:
            answer=Path(folder)/"answer.txt"
            text=answer.read_text(encoding="utf8",errors="replace") if answer.is_file() and not failed else text
    if failed or not text.strip():
        raise ValueError(explain(name,text+" "+err))
    return parse(text)


def frontier(name,prompt,schema,temperature=.7):
    token=settings.key(name)
    if not token:
        raise ValueError(f"Add a {NAMES[name]} API key in Settings, or choose Ollama.")
    data=settings.load()
    label=NAMES[name]
    chosen=data[f"{name}_model"] or settings.DEFAULTS[f"{name}_model"]
    ask_for=(f"{prompt}\n\nReply with one JSON object and nothing else. It must match this JSON schema:\n{json.dumps(schema)}")
    # Keys travel in headers only. An address ends up in logs and error texts.
    if name=="gemini":
        url=f"https://generativelanguage.googleapis.com/v1beta/models/{quote(chosen,safe='')}:generateContent"
        headers={"x-goog-api-key":token}
        payload={"contents":[{"parts":[{"text":ask_for}]}],"generationConfig":{"temperature":temperature,"responseMimeType":"application/json"}}
    else:
        url="https://openrouter.ai/api/v1/chat/completions" if name=="openrouter" else "https://api.groq.com/openai/v1/chat/completions"
        headers={"Authorization":f"Bearer {token}"}
        payload={"model":chosen,"temperature":temperature,"messages":[{"role":"user","content":ask_for}]}
    try:
        result=httpx.post(url,headers=headers,json=payload,timeout=180,trust_env=False)
    except httpx.TimeoutException:
        raise ValueError(f"{label} did not answer within 3 minutes. Try again or choose Ollama.") from None
    except httpx.HTTPError:
        raise ValueError(f"{label} cannot be reached. Check the internet connection, or choose Ollama.") from None
    if result.status_code==404:
        raise ValueError(f"{label} does not offer the model {chosen}. Choose another one in Settings.")
    if not result.is_success:
        raise ValueError(explain(name,result.text.replace(token,"…")))
    try:
        reply=result.json()
        if name=="gemini":
            text="".join(p.get("text","") for p in reply["candidates"][0]["content"]["parts"] if not p.get("thought"))
        else:
            text=reply["choices"][0]["message"]["content"]
        if not isinstance(text,str) or not text.strip():
            raise ValueError
    except (KeyError,IndexError,TypeError,AttributeError,ValueError):
        raise ValueError(f"{label} sent an empty or unknown answer. Try again or choose another model in Settings.") from None
    return parse(spoken(text))


def ask(prompt,schema,writer="ollama",temperature=.7):
    """One structured answer. Text leaves this computer only when writer names an online assistant."""
    if writer not in NAMES:
        raise ValueError("Unknown writer")
    for attempt in range(2):
        try:
            if writer=="ollama":
                data=local(prompt,schema,temperature=temperature,think=True)
            elif writer in FRONTIER:
                data=frontier(writer,prompt,schema,temperature)
            else:
                data=assistant(writer,prompt,schema)
            if fits(data,schema):
                return data
            problem="The writer left out required fields. Try again."
        except ValueError as exc:
            if "readable JSON" not in str(exc):
                raise
            problem=str(exc)
    raise ValueError(problem)


@lru_cache(maxsize=8)
def version(path,stamp):
    try:
        out=subprocess.run([path,"--version"],capture_output=True,timeout=15,env=clean_env(),creationflags=HIDDEN,
                           stdin=subprocess.DEVNULL).stdout.decode("utf8","replace")
        return (re.search(r"\d+\.\d+[\w.+-]*",out) or [""])[0]
    except (OSError,subprocess.SubprocessError):
        return ""


def assistants():
    """What is installed here and how each assistant can really take part."""
    models=installed()
    note=gpu_note() or "Private. Nothing leaves this computer."
    python=sys.executable
    entry={"mcpServers":{"videoforge":{"command":python,"args":[str(AGENT),"mcp"]}}}
    out=[dict(id="ollama",name="Ollama",installed=bool(models),version=ollama_json("/api/version").get("version",""),writer=True,
              uses=["Writes scripts and shot plans","Checks claims and pictures"],models=models,model=model(),
              vision=vision_model(),vision_models=[m for m in models if sees(m)],
              setup="",config=None,note=note)]
    saved=settings.public()
    for name in FRONTIER:
        ready=bool(saved.get(f"has_{name}"))
        out.append(dict(id=name,name=NAMES[name],installed=ready,version="",writer=True,models=[],
            uses=["Writes scripts and shot plans when chosen as the writer"],setup="",config=None,
            note="Uses the API key stored in studio Settings. Your topic, notes and script are sent to this service only when a project selects it."))
    for name in ("claude","codex"):
        path=binary(name)
        found=shutil.which(name)
        run=name if found else f'& "{path or name}"'
        scope="--transport stdio --scope user " if name=="claude" else ""
        out.append(dict(id=name,name=NAMES[name],installed=bool(path),
            version=version(path,Path(path).stat().st_mtime) if path else "",writer=True,
            uses=["Writes scripts and shot plans when chosen as the writer","Controls projects through MCP"],
            setup=f'{run} mcp add {scope}videoforge -- "{python}" "{AGENT}" mcp',config=entry,
            note="Uses your own sign-in and plan limits. The sign-in is checked the first time it writes. "
                 "Your brief, sources and script text are sent to it only when a project selects it as the writer."))
    cursor=shutil.which("cursor") or shutil.which("cursor-agent")
    out.append(dict(id="cursor",name="Cursor",installed=bool(cursor),version="",writer=False,
        uses=["Controls projects through MCP"],setup="",config=entry,
        note="Merge this entry into mcp.json in your .cursor folder, then reload Cursor."))
    out.append(dict(id="muse",name="Muse",installed=True,version="",writer=False,
        uses=["Calls the local studio API or MCP when it can reach this computer","File handoff when it cannot"],
        setup="",config={"http":"http://127.0.0.1:8003/api/studio","mcp":entry},
        note="If Muse can reach this computer, point it at the studio API or the MCP command. Otherwise download the handoff file, let it fill in the script, then import the result."))
    out.append(dict(id="chatgpt",name="ChatGPT on the web",installed=False,version="",writer=False,
        uses=["File handoff only"],setup="",config=None,
        note="Cannot reach this computer. Download the handoff file, let it fill in the script, then import the result."))
    return out
