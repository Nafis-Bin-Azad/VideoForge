"""Reconcile the initial read-only scan with targeted app, skill and model metadata."""
import json,csv,os,re,tomllib,collections
from pathlib import Path
from video_forge.studio_store import ROOT
from video_forge.studio_providers import VOICE_PYTHON
from video_forge.studio_cloud import _binary

base=ROOT/"inventory"
scan=json.loads((base/"inventory.json").read_text(encoding="utf8"))
home=Path.home()
items={}
for item in scan["items"]:
    path=Path(item["path"])
    name=path.name.lower()
    if item["kind"]=="model":
        if path.suffix==".bin" and not any(k in path.parts for k in ("ckpts","models","checkpoints","hub")):
            continue
        if "keymaps" in path.parts or path.suffix==".pkl" and "ckpts" not in path.parts:
            continue
        if item["bytes"]==0:
            item.update(health="empty file",reuse="no")
        if "kokoro" in str(path).lower():
            item.update(engine="Kokoro",license="Apache-2.0 base model, review voice provenance")
        if name.startswith(("zimage","z-image","qwen_image","wan2.2")):
            item["license"]="Apache-2.0 upstream, check derivative"
        if name.startswith("ltx-2.3"):
            item["license"]="LTX-2 Community License, review eligibility and redistribution"
        if name.startswith("ltx-2.5"):
            item["license"]="LTX-2.x Community License, review separately"
        if name.startswith("flux2-dev"):
            item.update(license="FLUX.2 dev restrictions, no commercial clearance",reuse="review license before use")
        if "ollama" in str(path).lower():
            item["engine"]="Ollama"
        if name in {"zimageturbo_quanto_bf16_int8.safetensors","qwen3_bf16.safetensors",
                "ltx-2.3-22b-distilled-q4_k_m_light.gguf","kokoro-v1_0.pth","am_michael.pt",
                "z-image-turbo-fun-controlnet-union2.1_quanto_bf16_int8.safetensors"}:
            item.update(health="produced media on this PC",reuse="yes",missing_dependencies="none observed for tested preset")
    items[str(path)]=item

def add(p,name,kind,version="unknown",health="detected only"):
    if p.is_file():
        record=dict.fromkeys(next(iter(items.values())).keys(),"unknown")
        record.update(name=name,path=str(p),version=version,kind=kind,health=health,bytes=p.stat().st_size)
        items[str(p)]=record

add(VOICE_PYTHON,"Kokoro CPU runtime","runtime",health="produced media on this PC")
try:
    add(_binary(),"Higgsfield CLI","tool",health="requires account authentication")
except RuntimeError:
    pass
for cache in (home/".codex/plugins/cache",home/".claude/skills",home/".agents/skills"):
    if cache.exists():
        for path in cache.rglob("SKILL.md"):
            add(path,path.parent.name,"skill")
codex=home/".codex/config.toml"
if codex.exists():
    servers=tomllib.loads(codex.read_text(encoding="utf8")).get("mcp_servers",{})
    scan["codex_mcp_names"]=list(servers)
# Record names only. Do not copy arguments, URLs, credentials or environment variables.
for p in (home/".cursor/mcp.json",home/".claude.json"):
    if p.exists():
        try:
            scan[p.name+"_mcp_names"]=list(json.loads(p.read_text(encoding="utf8")).get("mcpServers",{}))
        except ValueError:
            pass
scan["items"]=list(items.values())
models=[item for item in scan["items"] if item["kind"]=="model"]
duplicate=sum(item["bytes"] for item in models if item["duplicate"].startswith("duplicate of"))
summary=collections.Counter(i["kind"] for i in items.values())
(base/"inventory.json").write_text(json.dumps(scan,indent=2),encoding="utf8")
with (base/"inventory.csv").open("w",newline="",encoding="utf-8-sig") as file:
    writer=csv.DictWriter(file,fieldnames=next(iter(items.values())).keys())
    writer.writeheader()
    writer.writerows(items.values())
(base/"models.json").write_text(json.dumps(models,indent=2),encoding="utf8")
used=[i for i in models if i["reuse"]=="yes"]
(base/"reuse.json").write_text(json.dumps(dict(files=used,model_downloads=[],duplicate_bytes=duplicate,
          bytes_avoided_for_verified_components=sum(i["bytes"] for i in used),deleted_bytes=0),indent=2),encoding="utf8")
(base/"audit.md").write_text(f"""# VideoForge Windows inventory

The pre-installation scan ran at {scan['scanned_at']}. The system reported {scan['gpu']} (GPU, driver, VRAM total/free in MiB, compute capability) and {scan['free_bytes']/2**30:.1f} GiB free on C. Google Drive was excluded. The scan skipped {len(scan['skipped'])} locations. See inventory.json for coverage.

The registry excludes application binaries and key maps. It includes supporting weights and incomplete cache entries. A detected file does not establish a working model. The registry records tests on selected components. Unknown versions, licensing and missing dependencies require review.

## Storage

No weights were downloaded or deleted. Reusing the {len(used)} verified components avoided at least {sum(i['bytes'] for i in used)/2**30:.2f} GiB of copies. Matching size and samples triggered full SHA-256 comparison. Matching copies total {duplicate/2**30:.2f} GiB excluding hard links. Reclaiming them may break engine paths. Actual reclaimed space is zero.

## Counts

"""+"\n".join(f"- {count} {kind}" for kind,count in summary.items())+"\n\n## Findings\n\n"+"\n".join(
    f"- {i['name']} · {i['health']} · {i['version']} · {i['path']} · {i['duplicate']}" for i in items.values() if i["kind"]!="skill"),encoding="utf8")
print(summary,"duplicate bytes",duplicate,"tested component bytes",sum(i["bytes"] for i in used))

