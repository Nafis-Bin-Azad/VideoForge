from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Optional

import typer

from video_forge.config import BACKEND_DIR
from video_forge.logging_config import setup_logging

logger = logging.getLogger(__name__)

app = typer.Typer(
    name="video-forge",
    help="AI-powered video content studio with trend research and autonomous production.",
    no_args_is_help=True,
)


_verbose_flag = False


@app.callback()
def _main_callback(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable DEBUG-level logging"),
) -> None:
    global _verbose_flag
    _verbose_flag = verbose
    from video_forge.config import get_settings
    settings = get_settings()
    setup_logging(
        level=settings.log_level,
        verbose=verbose,
        log_file=None if verbose else str(BACKEND_DIR / "data" / "logs" / "video_forge.log"),
    )


def _run_async(coro):
    return asyncio.run(coro)


async def _init_app(config: str = ""):
    import os
    if config:
        os.environ["ATF_CONFIG"] = config

    from video_forge.config import reset_settings
    reset_settings()
    from video_forge.database import init_db
    from video_forge.providers.llm.registry import init_llm_registry
    from video_forge.research.engine import init_research_engine

    await init_db()
    await init_llm_registry()
    await init_research_engine()


def _output(data, as_json: bool = False):
    if as_json:
        if hasattr(data, "model_dump"):
            data = data.model_dump()
        typer.echo(json.dumps(data, indent=2, default=str))
    else:
        if hasattr(data, "model_dump"):
            data = data.model_dump()
        if isinstance(data, dict):
            for key, value in data.items():
                typer.echo(f"  {key}: {value}")
        else:
            typer.echo(str(data))


def _parse_character_input_images(
    image: list[str],
    front: list[str],
    back: list[str],
    left: list[str],
    right: list[str],
    extra: list[str],
):
    from video_forge.core.schemas.asset import CharacterInputImage

    items: list[CharacterInputImage] = []
    for path in image:
        items.append(CharacterInputImage(path=path, role="extra", label="reference"))
    for path in front:
        items.append(CharacterInputImage(path=path, role="front", label="front"))
    for path in back:
        items.append(CharacterInputImage(path=path, role="back", label="back"))
    for path in left:
        items.append(CharacterInputImage(path=path, role="left", label="left"))
    for path in right:
        items.append(CharacterInputImage(path=path, role="right", label="right"))
    for path in extra:
        items.append(CharacterInputImage(path=path, role="extra", label="extra"))
    return items


@app.command("scan-trends")
def scan_trends(
    sources: Optional[str] = typer.Option(None, help="Comma-separated source names"),
    max_trends: int = typer.Option(50, help="Max trends per source"),
    region: str = typer.Option("global", help="Region code"),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON"),
    config: str = typer.Option("", "--config", help="Config file path"),
):
    """Scan for current trends across configured sources."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.schemas.research import ResearchRequest
        from video_forge.research.engine import get_research_engine

        engine = get_research_engine()
        source_list = sources.split(",") if sources else None
        result = await engine.scan_trends(ResearchRequest(
            sources=source_list, max_trends=max_trends, regions=[region],
        ))

        if as_json:
            _output(result, as_json=True)
        else:
            typer.echo(f"\n{'='*60}")
            typer.echo(f"  TREND SCAN RESULTS")
            typer.echo(f"{'='*60}")
            typer.echo(f"  Sources queried: {result.total_sources_queried}")
            typer.echo(f"  Raw trends: {result.total_raw_trends}")
            typer.echo(f"  Clusters: {result.total_clusters}")
            typer.echo(f"  Time: {result.processing_time_seconds}s")
            typer.echo(f"\n  TOP CLUSTERS:")
            for i, c in enumerate(result.top_clusters[:10], 1):
                typer.echo(f"    {i}. {c.canonical_topic} (score: {c.composite_score})")

    _run_async(_run())


@app.command("research-topic")
def research_topic(
    query: str = typer.Argument(..., help="Topic to research"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Deep-research a specific topic for video potential."""

    async def _run():
        await _init_app(config=config)
        from video_forge.research.engine import get_research_engine

        engine = get_research_engine()
        result = await engine.research_topic(query)
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("generate-ideas")
def generate_ideas(
    from_trends: str = typer.Option("top10", help="Use 'top10' or cluster IDs"),
    user_idea: Optional[str] = typer.Option(None, help="Your own story idea"),
    num_concepts: int = typer.Option(3, help="Number of concepts to generate"),
    auto_select: bool = typer.Option(True, help="Auto-select best concept"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Generate video concept ideas from trends or user input."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.enums import StoryGenerationMode
        from video_forge.core.schemas.story import StoryCommitteeRequest
        from video_forge.story.committee import StoryCommittee

        mode = StoryGenerationMode.USER_IDEA if user_idea else StoryGenerationMode.TREND_TO_STORY
        committee = StoryCommittee()
        result = await committee.run(StoryCommitteeRequest(
            user_idea=user_idea, mode=mode,
            num_concepts=num_concepts, auto_select=auto_select,
        ))

        if as_json:
            _output(result, as_json=True)
        else:
            typer.echo(f"\n{'='*60}")
            typer.echo(f"  STORY COMMITTEE RESULTS")
            typer.echo(f"{'='*60}")
            for i, concept in enumerate(result.concepts, 1):
                typer.echo(f"\n  {i}. {concept.title}")
                typer.echo(f"     {concept.logline}")
                typer.echo(f"     Genre: {', '.join(concept.genre)}")
            if result.selected_concept:
                typer.echo(f"\n  SELECTED: {result.selected_concept.title}")
                typer.echo(f"  Reason: {result.selection_reasoning[:200]}")

    _run_async(_run())


@app.command("create-project")
def create_project(
    concept_id: str = typer.Argument(..., help="Concept ID to attach to the project"),
    project_name: Optional[str] = typer.Option(None, "--name", help="Project display name"),
    output_format: str = typer.Option("short_20s", help="Output format (e.g. short_20s, clip_10s)"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Create a new project from a selected concept."""

    async def _run():
        import uuid

        await _init_app(config=config)
        from video_forge.api.routes.projects import persist_project_brief, summary_for_project
        from video_forge.core.enums import ProjectOutputFormat
        from video_forge.core.schemas.project import ProjectCreate
        from video_forge.core.schemas.story import ConceptCandidate
        from video_forge.database import get_db_session
        from video_forge.planning.project_planner import ProjectPlanner

        try:
            fmt = ProjectOutputFormat(output_format)
        except ValueError:
            fmt = ProjectOutputFormat.SHORT_20S

        concept = ConceptCandidate(
            concept_id=concept_id,
            title=project_name or "Untitled Project",
            logline="",
            story_outline="",
            main_characters=[],
        )
        create_req = ProjectCreate(
            title=project_name or concept.title,
            concept_id=concept_id,
            output_format=fmt,
        )
        planner = ProjectPlanner()
        brief = await planner.create_project(concept, create_req)
        async with get_db_session() as session:
            pm = await persist_project_brief(session, brief)
            summary = await summary_for_project(session, pm)

        _output(summary, as_json=as_json)

    _run_async(_run())


@app.command("render-project")
def render_project(
    project: str = typer.Argument(..., help="Project ID"),
    profile: str = typer.Option("balanced", help="Performance profile"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Render all shots in a project."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.enums import JobStage
        from video_forge.core.schemas.job import JobCreate
        from video_forge.database import get_db_session
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        async with get_db_session() as session:
            mgr = JobManager()
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="render_project",
                    project_id=project,
                    stage=JobStage.STILL_GENERATION,
                    parameters={"profile": profile, "project_id": project},
                    tags=[f"profile:{profile}"],
                ),
            )
            if job is None:
                typer.echo("Failed to create render job", err=True)
                raise typer.Exit(1)
            job_id = job.job_id

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id)
        if result is None:
            typer.echo("Render job failed or job not found", err=True)
            raise typer.Exit(1)
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("status")
def job_status(
    job_id: str = typer.Argument(..., help="Job ID"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Check the status of a job."""

    async def _run():
        await _init_app(config=config)
        from video_forge.database import get_db_session
        from video_forge.jobs.manager import JobManager

        mgr = JobManager()
        async with get_db_session() as session:
            job = await mgr.get_job(session, job_id)
            if job is None:
                typer.echo(f"Job not found: {job_id}", err=True)
                raise typer.Exit(1)
            _output(job, as_json=as_json)

    _run_async(_run())


@app.command("retry")
def retry_job(
    job_id: str = typer.Argument(..., help="Job ID to retry"),
    config: str = typer.Option("", "--config"),
):
    """Retry a failed job."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.enums import JobStatus
        from video_forge.core.schemas.job import JobUpdate
        from video_forge.database import get_db_session
        from video_forge.jobs.manager import JobManager

        mgr = JobManager()
        async with get_db_session() as session:
            await mgr.update_job(session, job_id, JobUpdate(status=JobStatus.QUEUED))
        typer.echo(f"Job {job_id} queued for retry")

    _run_async(_run())


@app.command("resume")
def resume_job(
    job_id: str = typer.Argument(..., help="Job ID to resume"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Resume a paused or partially completed job."""

    async def _run():
        await _init_app(config=config)
        from video_forge.database import get_db_session
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        async with get_db_session() as session:
            mgr = JobManager()
            existing = await mgr.get_job(session, job_id)
            if existing is None:
                typer.echo(f"Job not found: {job_id}", err=True)
                raise typer.Exit(1)

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id, resume=True)
        if result is None:
            typer.echo("Resume failed", err=True)
            raise typer.Exit(1)
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("cancel")
def cancel_job(
    job_id: str = typer.Argument(..., help="Job ID to cancel"),
    config: str = typer.Option("", "--config"),
):
    """Cancel a running or queued job."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.enums import JobStatus
        from video_forge.core.schemas.job import JobUpdate
        from video_forge.database import get_db_session
        from video_forge.jobs.manager import JobManager

        mgr = JobManager()
        async with get_db_session() as session:
            await mgr.update_job(session, job_id, JobUpdate(status=JobStatus.CANCELLED))
        typer.echo(f"Job {job_id} cancelled")

    _run_async(_run())


@app.command("create-video")
def create_video(
    idea: str = typer.Option("", "--idea", "-i", help="Your story idea or prompt"),
    trend_mode: bool = typer.Option(False, "--trend-mode", help="Use trend research to pick a story"),
    num_concepts: int = typer.Option(3, "--concepts", help="Number of concepts to generate"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan but don't execute"),
):
    """Run the full story-to-video pipeline from a user idea or trend scan."""

    if not idea and not trend_mode:
        typer.echo("ERROR: Provide --idea 'your story' or --trend-mode", err=True)
        raise typer.Exit(1)

    async def _run():
        await _init_app(config=config)

        if dry_run:
            typer.echo("[DRY RUN] Would run full pipeline:")
            if trend_mode:
                typer.echo("  1. Scan trends -> enrich")
            typer.echo("  2. Generate story concepts -> judge -> select")
            typer.echo("  3. Plan scenes and shots")
            typer.echo("  4. Generate still images per shot")
            typer.echo("  5. Generate video clips from images")
            typer.echo("  6. Extract last frames for continuity")
            typer.echo("  7. Generate audio/subtitles if applicable")
            typer.echo("  8. Mux into final video")
            typer.echo("  9. QC, finalize, report")
            if idea:
                typer.echo(f"  Idea: {idea}")
            return

        from video_forge.core.enums import JobStage
        from video_forge.core.schemas.job import JobCreate
        from video_forge.database import get_db_session
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        params: dict = {
            "num_concepts": num_concepts,
            "include_trends": trend_mode,
        }
        if idea:
            params["user_idea"] = idea

        first_stage = JobStage.TREND_COLLECTION if trend_mode else JobStage.IDEA_GENERATION

        async with get_db_session() as session:
            mgr = JobManager()
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="full_pipeline",
                    stage=first_stage,
                    parameters=params,
                    tags=["create-video", "trend" if trend_mode else "user-idea"],
                ),
            )
            if job is None:
                typer.echo("Failed to create pipeline job", err=True)
                raise typer.Exit(1)
            job_id = job.job_id

        typer.echo(f"Pipeline job created: {job_id}")
        typer.echo(f"Mode: {'trend-driven' if trend_mode else 'user-idea'}")
        if idea:
            typer.echo(f"Idea: {idea}")
        typer.echo("Running full pipeline...")

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id)

        if result is None:
            typer.echo("Pipeline failed or job not found", err=True)
            raise typer.Exit(1)

        typer.echo("\n" + "=" * 60)
        typer.echo("  PIPELINE COMPLETE")
        typer.echo("=" * 60)
        typer.echo(f"  Status: {result.status.value}")
        typer.echo(f"  Job ID: {result.job_id}")

        for stage_result in result.stages:
            outputs = stage_result.outputs or {}
            status_icon = "[OK]" if stage_result.status.value == "completed" else "[FAIL]"
            typer.echo(f"  {status_icon} {stage_result.stage.value} ({stage_result.duration_seconds}s)")
            if outputs.get("output_path"):
                typer.echo(f"       -> {outputs['output_path']}")
            if outputs.get("manifest_path"):
                typer.echo(f"       -> {outputs['manifest_path']}")
            if outputs.get("report_path"):
                typer.echo(f"       -> {outputs['report_path']}")

        final_out = None
        for stage_result in result.stages:
            outs = stage_result.outputs or {}
            if outs.get("output_path") and "final" in outs["output_path"]:
                final_out = outs["output_path"]
            if outs.get("manifest_path"):
                final_out = final_out or outs["manifest_path"]

        if final_out:
            typer.echo(f"\n  FINAL OUTPUT: {final_out}")

        if as_json:
            _output(result, as_json=True)

    _run_async(_run())


@app.command("agent-loop")
def agent_loop(
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Run one autonomous VideoForge development loop status cycle."""

    async def _run():
        await _init_app(config=config)
        from pathlib import Path
        from datetime import datetime

        root = Path(__file__).resolve().parents[3]
        status_dir = root / "openclaw" / "video-forge" / "status"
        status_dir.mkdir(parents=True, exist_ok=True)

        summary = {
            "timestamp": datetime.now().astimezone().isoformat(),
            "repo_root": str(root),
            "message": "Autonomous dev loop checkpoint created. Continue highest-priority unfinished task from AGENTS.md.",
            "next_action": "Audit repo, implement highest-priority core-pipeline slice, validate, update status.",
        }
        (status_dir / "agent-loop.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        (status_dir / "last-dev-cycle.md").write_text(
            "\n".join([
                "# VideoForge dev loop",
                "",
                f"- Time: {summary['timestamp']}",
                "- Status: checkpoint written",
                f"- Next action: {summary['next_action']}",
            ]),
            encoding="utf-8",
        )
        _output(summary, as_json=as_json)

    _run_async(_run())


@app.command("nightly-run")
def nightly_run(
    config_file: str = typer.Option("configs/nightly.yaml", "--config"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan but don't execute"),
    as_json: bool = typer.Option(False, "--json"),
):
    """Execute a full autonomous nightly pipeline."""

    async def _run():
        await _init_app(config=config_file)
        typer.echo("Starting nightly autonomous run...")

        if dry_run:
            typer.echo("[DRY RUN] Would: scan trends -> generate ideas -> select -> plan -> render -> report")
            return

        from video_forge.core.enums import JobStage
        from video_forge.core.schemas.job import JobCreate
        from video_forge.database import get_db_session
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        async with get_db_session() as session:
            mgr = JobManager()
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="nightly_run",
                    stage=JobStage.TREND_COLLECTION,
                    parameters={
                        "max_trends": 50,
                        "regions": ["US"],
                        "num_concepts": 3,
                    },
                    tags=["nightly"],
                ),
            )
            if job is None:
                typer.echo("Failed to create nightly job", err=True)
                raise typer.Exit(1)
            job_id = job.job_id

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id)
        if result is None:
            typer.echo("Nightly job failed", err=True)
            raise typer.Exit(1)

        typer.echo("\n" + "=" * 60)
        typer.echo("  MORNING REPORT (job summary)")
        typer.echo("=" * 60)
        report_path = (result.result or {}).get("report_path")
        if report_path:
            typer.echo(f"  Report file: {report_path}")
        for stage in result.stages:
            if stage.stage == JobStage.REPORTING and stage.outputs:
                typer.echo(f"  Reporting outputs: {stage.outputs}")
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("morning-report")
def morning_report(
    date: str = typer.Option("today", help="Date for report"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Generate or display the morning report."""

    async def _run():
        await _init_app(config=config)
        from video_forge.core.enums import ReportType
        from video_forge.core.schemas.report import ReportRequest
        from video_forge.reports.generator import ReportGenerator

        gen = ReportGenerator()
        result = await gen.generate(ReportRequest(
            report_type=ReportType.MORNING, date=date if date != "today" else None,
        ))
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("train-lora")
def train_lora(
    dataset: str = typer.Argument(..., help="Path to training dataset"),
    name: str = typer.Option("", help="LoRA name"),
    steps: int = typer.Option(1000, help="Training steps"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Queue a LoRA training job."""

    async def _run():
        await _init_app(config=config)
        from video_forge.assets.lora_trainer import get_lora_trainer
        from video_forge.core.schemas.asset import LoRATrainingRequest

        trainer = get_lora_trainer()
        req = LoRATrainingRequest(name=name or dataset.split("/")[-1], dataset_path=dataset, training_steps=steps)
        status = await trainer.submit_training(req)
        _output(status, as_json=as_json)

    _run_async(_run())


@app.command("build-character")
def build_character(
    name: str = typer.Option(..., "--name", help="Character name"),
    description: str = typer.Option("", "--description", help="Optional character description"),
    image: list[str] = typer.Option([], "--image", help="Generic reference image path"),
    front: list[str] = typer.Option([], "--front", help="Front/main reference image path"),
    back: list[str] = typer.Option([], "--back", help="Back reference image path"),
    left: list[str] = typer.Option([], "--left", help="Left-side reference image path"),
    right: list[str] = typer.Option([], "--right", help="Right-side reference image path"),
    extra: list[str] = typer.Option([], "--extra", help="Extra reference image path"),
    steps: int = typer.Option(1000, "--steps", help="LoRA training steps"),
    wait: bool = typer.Option(False, "--wait", help="Wait for training to finish before returning"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """Create a character card, build a training dataset, and queue training."""

    async def _run():
        await _init_app(config=config)
        from video_forge.assets.character_factory import get_character_factory
        from video_forge.core.schemas.asset import CharacterFactoryRequest
        from video_forge.database import get_db_session

        images = _parse_character_input_images(image, front, back, left, right, extra)
        request = CharacterFactoryRequest(
            name=name,
            description=description,
            images=images,
            training_steps=steps,
            wait_for_training=wait,
            auto_train=True,
        )

        factory = get_character_factory()
        async with get_db_session() as session:
            result = await factory.create_character(session, request)
            await session.commit()
        _output(result, as_json=as_json)

    _run_async(_run())


@app.command("list-loras")
def list_loras(
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """List all registered LoRAs."""

    async def _run():
        await _init_app(config=config)
        from video_forge.assets.lora_manager import LoRAManager
        from video_forge.database import get_db_session

        mgr = LoRAManager()
        async with get_db_session() as session:
            loras = await mgr.list_all(session)
            if as_json:
                _output([l.model_dump() for l in loras], as_json=True)
            else:
                if not loras:
                    typer.echo("No LoRAs registered.")
                for l in loras:
                    typer.echo(f"  {l.lora_id[:8]}  {l.name}  ({l.model_family})  {l.path}")

    _run_async(_run())


@app.command("list-style-packs")
def list_style_packs(
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
):
    """List all style packs."""

    async def _run():
        await _init_app(config=config)
        from video_forge.assets.style_manager import StyleManager
        from video_forge.database import get_db_session

        mgr = StyleManager()
        async with get_db_session() as session:
            packs = await mgr.list_all(session)
            if as_json:
                _output([p.model_dump() for p in packs], as_json=True)
            else:
                if not packs:
                    typer.echo("No style packs registered.")
                for p in packs:
                    typer.echo(f"  {p.pack_id[:8]}  {p.name}  ({len(p.images)} images)")

    _run_async(_run())


@app.command("create-scene")
def create_scene(
    concept: str = typer.Option("", "--concept", "-c", help="Short scene concept"),
    quality: str = typer.Option("scene_safe_test", "--quality", "-q", help="Quality preset"),
    backend: str = typer.Option("ltx23", "--backend", "-b", help="Video backend (ltx23 or wan)"),
    scene_length: str = typer.Option("short", "--scene-length", help="Planned scene length profile"),
    render_scope: str = typer.Option("validation_segment", "--render-scope", help="Render scope: validation_segment or full_scene"),
    as_json: bool = typer.Option(False, "--json"),
    config: str = typer.Option("", "--config"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan but don't render"),
):
    """Generate a single consistent video scene from a concept."""

    if not concept:
        typer.echo("ERROR: Provide --concept 'your scene idea'", err=True)
        raise typer.Exit(1)

    async def _run():
        await _init_app(config=config)

        if dry_run:
            typer.echo("[DRY RUN] Would run single-scene pipeline:")
            typer.echo(f"  Concept: {concept}")
            typer.echo(f"  Quality: {quality}")
            typer.echo(f"  Backend: {backend}")
            typer.echo(f"  Scene length: {scene_length}")
            typer.echo(f"  Render scope: {render_scope}")
            typer.echo("  1. Scene planning (bible + shots)")
            typer.echo("  2. Generate keyframe images")
            typer.echo("  3. Generate proof clip or full scene render")
            typer.echo("  4. Generate audio/subtitles")
            typer.echo("  5. Mux final scene")
            return

        from video_forge.core.enums import JobStage
        from video_forge.core.schemas.job import JobCreate
        from video_forge.database import get_db_session
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        async with get_db_session() as session:
            mgr = JobManager()
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="single_scene",
                    stage=JobStage.SCENE_PLANNING,
                    parameters={
                        "concept": concept,
                        "quality_preset": quality,
                        "backend": backend,
                        "scene_length": scene_length,
                        "duration_profile": scene_length,
                        "render_scope": render_scope,
                    },
                    tags=["create-scene", f"backend:{backend}", f"quality:{quality}"],
                ),
            )
            if job is None:
                typer.echo("Failed to create scene job", err=True)
                raise typer.Exit(1)
            job_id = job.job_id

        typer.echo(f"Scene job created: {job_id}")
        typer.echo(f"Concept: {concept}")
        typer.echo(f"Quality: {quality}")
        typer.echo(f"Backend: {backend}")
        typer.echo(f"Scene length: {scene_length}")
        typer.echo(f"Render scope: {render_scope}")
        typer.echo("Running single-scene pipeline...")

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id)

        if result is None:
            typer.echo("Scene pipeline failed", err=True)
            raise typer.Exit(1)

        typer.echo("\n" + "=" * 60)
        typer.echo("  SCENE PIPELINE COMPLETE")
        typer.echo("=" * 60)
        typer.echo(f"  Status: {result.status.value}")
        typer.echo(f"  Job ID: {result.job_id}")

        for stage_result in result.stages:
            outputs = stage_result.outputs or {}
            status_icon = "[OK]" if stage_result.status.value == "completed" else "[FAIL]"
            typer.echo(f"  {status_icon} {stage_result.stage.value} ({stage_result.duration_seconds}s)")
            if outputs.get("scene_title"):
                typer.echo(f"       Scene: {outputs['scene_title']}")
            if outputs.get("shots_planned"):
                typer.echo(f"       Shots: {outputs['shots_planned']}")
            if outputs.get("output_path"):
                typer.echo(f"       -> {outputs['output_path']}")

        final_out = None
        for stage_result in result.stages:
            outs = stage_result.outputs or {}
            if outs.get("output_path") and "final" in outs["output_path"]:
                final_out = outs["output_path"]
            if outs.get("manifest_path"):
                final_out = final_out or outs["manifest_path"]

        if final_out:
            typer.echo(f"\n  FINAL OUTPUT: {final_out}")

        if as_json:
            _output(result, as_json=True)

    _run_async(_run())


if __name__ == "__main__":
    app()
