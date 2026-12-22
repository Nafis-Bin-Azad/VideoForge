"""Reference sheets for recurring characters. Every later drawing is generated from these."""
from video_forge import studio_providers as providers
from video_forge.studio_render import import_asset
from video_forge.studio_store import uid


def sheet_task(cut,person):
    prompt=(f"{cut.style.strip()} Character design sheet drawing of exactly one character: {person.look or person.name}. "
            "Full body, standing, facing slightly right, relaxed arms, friendly neutral expression, head to shoes visible, "
            "centred on a plain flat cream background. Simple bold shapes that are easy to redraw. No text, no extra figures.")
    return dict(model_type=providers.KLEIN,seed=int(person.id[:7],16),prompt=" ".join(prompt.split()),resolution="1024x1024",
                num_inference_steps=4,guidance_scale=1,embedded_guidance_scale=1,image_mode=1,batch_size=1,output_filename=uid())


def design(run,cut,members,pin):
    """Pin one sheet per person. Existing sheets are replaced only when asked for by ID."""
    drawn=[p for p in members if p.rig]
    painted=[p for p in members if not p.rig]
    for person in drawn:
        from video_forge.studio_stage import portrait
        run.progress(5,f"Drawing {person.name}")
        work=run.workdir()
        work.mkdir(parents=True,exist_ok=True)
        path=work/"sheet.png"
        portrait(person.rig,path)
        pin(person,import_asset(run.pid,path,"visual",dict(provider="stage",rig=person.rig,cost_credits=0)))
    if not painted:
        return
    tasks=[sheet_task(cut,p) for p in painted]
    for i,person in enumerate(painted):
        # Asking again for a finished sheet should offer a different design.
        if person.sheet:
            tasks[i]["seed"]=(tasks[i]["seed"]+int(person.sheet[:7],16))%4294967295
    run.progress(10,"Designing characters")
    errors=providers.wan_batch(run.pid,tasks,run.workdir(),
        lambda i,n,m:run.progress(100*(i+n/max(1,m))/len(tasks),f"Designing {painted[i].name}"),
        lambda i,key:pin(painted[i],key),run.poll)
    if errors:
        raise ValueError(f"{painted[next(iter(errors))].name}: {next(iter(errors.values()))}")
