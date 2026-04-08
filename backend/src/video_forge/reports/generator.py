from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.enums import ReportFormat, ReportType
from video_forge.core.models.asset import LoRAModel
from video_forge.core.models.job import JobModel, JobStageModel
from video_forge.core.models.research import ConceptModel, TrendClusterModel, TrendRecordModel
from video_forge.core.schemas.report import (
    ConceptSummary,
    FailureSummary,
    LoRATrainingReport,
    MorningReport,
    OutputFileSummary,
    RenderReport,
    ReportRequest,
    ResearchReport,
    TrendSummary,
)

logger = logging.getLogger(__name__)

_MORNING_REPORT_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{ title }}</title>
<style>
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: #0f0d1a; color: #e0ddf0; margin: 0; padding: 2rem; }
  .container { max-width: 900px; margin: 0 auto; }
  h1 { color: #a78bfa; border-bottom: 2px solid #3b2d6b; padding-bottom: .5rem; }
  h2 { color: #c4b5fd; margin-top: 2rem; }
  .card { background: #1a1730; border: 1px solid #2d2650; border-radius: 8px; padding: 1.2rem; margin: .8rem 0; }
  .stat { display: inline-block; margin-right: 2rem; }
  .stat-value { font-size: 1.6rem; font-weight: 700; color: #a78bfa; }
  .stat-label { font-size: .85rem; color: #8b85a8; }
  .badge { display: inline-block; padding: .2rem .6rem; border-radius: 4px; font-size: .8rem; font-weight: 600; }
  .badge-success { background: #166534; color: #86efac; }
  .badge-fail { background: #7f1d1d; color: #fca5a5; }
  .badge-selected { background: #4c1d95; color: #c4b5fd; }
  table { width: 100%; border-collapse: collapse; margin-top: .5rem; }
  th, td { text-align: left; padding: .5rem .8rem; border-bottom: 1px solid #2d2650; }
  th { color: #8b85a8; font-weight: 600; }
  .score-bar { height: 6px; background: #2d2650; border-radius: 3px; overflow: hidden; }
  .score-fill { height: 100%; background: linear-gradient(90deg, #8b5cf6, #f43f5e); border-radius: 3px; }
  .failure-item { padding: .5rem 0; border-bottom: 1px solid #2d2650; }
  .failure-stage { color: #f43f5e; font-weight: 600; }
  footer { margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #2d2650; color: #6b6580; font-size: .8rem; }
</style>
</head>
<body>
<div class="container">
  <h1>{{ title }}</h1>
  <p>Generated: {{ generated_at }}</p>

  <div class="card">
    <div class="stat"><div class="stat-value">{{ trends_scanned }}</div><div class="stat-label">Trends Scanned</div></div>
    <div class="stat"><div class="stat-value">{{ trends_clusters }}</div><div class="stat-label">Clusters</div></div>
    <div class="stat"><div class="stat-value">{{ concepts_count }}</div><div class="stat-label">Concepts</div></div>
    <div class="stat"><div class="stat-value">{{ outputs_count }}</div><div class="stat-label">Outputs</div></div>
    <div class="stat"><div class="stat-value">{{ failures_count }}</div><div class="stat-label">Failures</div></div>
  </div>

  {% if selected_concept %}
  <h2>Selected Concept</h2>
  <div class="card">
    <strong>{{ selected_concept.title }}</strong> <span class="badge badge-selected">Score: {{ "%.1f"|format(selected_concept.overall_score) }}</span>
    {% if selection_reasoning %}<p>{{ selection_reasoning }}</p>{% endif %}
  </div>
  {% endif %}

  {% if concepts %}
  <h2>Generated Concepts</h2>
  <table>
    <tr><th>Title</th><th>Score</th><th>Status</th></tr>
    {% for c in concepts %}
    <tr>
      <td>{{ c.title }}</td>
      <td>
        <div class="score-bar"><div class="score-fill" style="width:{{ (c.overall_score * 10)|int }}%"></div></div>
        {{ "%.2f"|format(c.overall_score) }}
      </td>
      <td>{% if c.selected %}<span class="badge badge-selected">Selected</span>{% endif %}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  {% if outputs %}
  <h2>Output Files</h2>
  <table>
    <tr><th>Path</th><th>Type</th><th>QC</th></tr>
    {% for o in outputs %}
    <tr>
      <td>{{ o.path }}</td>
      <td>{{ o.file_type }}</td>
      <td>{% if o.qc_passed %}<span class="badge badge-success">Pass</span>{% else %}<span class="badge badge-fail">Fail</span>{% endif %}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  {% if failures %}
  <h2>Failures</h2>
  {% for f in failures %}
  <div class="failure-item">
    <span class="failure-stage">[{{ f.stage }}]</span> {{ f.error }}
    {% if f.retries_attempted %} ({{ f.retries_attempted }} retries){% endif %}
  </div>
  {% endfor %}
  {% endif %}

  <footer>VideoForge &mdash; Morning Report</footer>
</div>
</body>
</html>
"""

_REPORT_HTML_GENERIC = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{ title }}</title>
<style>
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: #0f0d1a; color: #e0ddf0; margin: 0; padding: 2rem; }
  .container { max-width: 900px; margin: 0 auto; }
  h1 { color: #a78bfa; }
  pre { background: #1a1730; border: 1px solid #2d2650; border-radius: 8px; padding: 1.2rem; overflow-x: auto; }
  footer { margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #2d2650; color: #6b6580; font-size: .8rem; }
</style>
</head>
<body>
<div class="container">
  <h1>{{ title }}</h1>
  <pre>{{ content }}</pre>
  <footer>VideoForge</footer>
</div>
</body>
</html>
"""


class ReportGenerator:
    def __init__(self, session: AsyncSession | None = None):
        self._session = session

    def set_session(self, session: AsyncSession) -> None:
        self._session = session

    async def generate(self, request: ReportRequest) -> dict[str, Any]:
        if request.report_type == ReportType.MORNING:
            report = await self._morning_report(request)
        elif request.report_type == ReportType.RESEARCH:
            report = await self._research_report(request)
        elif request.report_type == ReportType.RENDER_FAILURE:
            report = await self._render_report(request)
        elif request.report_type == ReportType.LORA_TRAINING:
            report = await self._lora_training_report(request)
        else:
            report = await self._generic_report(request)

        output = report.model_dump()

        if request.format == ReportFormat.MARKDOWN:
            output["_markdown"] = self._to_markdown(report)
        elif request.format == ReportFormat.HTML:
            output["_html"] = self._to_html(report)

        return output

    async def _morning_report(self, request: ReportRequest) -> MorningReport:
        report_date = request.date or datetime.utcnow().strftime("%Y-%m-%d")
        report_id = str(uuid.uuid4())

        if self._session is None:
            return MorningReport(report_id=report_id, date=report_date)

        day_start = datetime.strptime(report_date, "%Y-%m-%d")
        day_end = day_start + timedelta(days=1)

        trend_count_q = select(func.count()).select_from(TrendRecordModel).where(
            TrendRecordModel.collected_at >= day_start,
            TrendRecordModel.collected_at < day_end,
        )
        trend_count = (await self._session.execute(trend_count_q)).scalar() or 0

        cluster_count_q = select(func.count()).select_from(TrendClusterModel).where(
            TrendClusterModel.created_at >= day_start,
            TrendClusterModel.created_at < day_end,
        )
        cluster_count = (await self._session.execute(cluster_count_q)).scalar() or 0

        top_clusters_q = (
            select(TrendClusterModel)
            .where(TrendClusterModel.created_at >= day_start, TrendClusterModel.created_at < day_end)
            .order_by(TrendClusterModel.composite_score.desc())
            .limit(10)
        )
        top_clusters_result = (await self._session.execute(top_clusters_q)).scalars().all()
        top_topics = [
            {"topic": c.canonical_topic, "score": c.composite_score, "momentum": c.momentum}
            for c in top_clusters_result
        ]

        sources_q = (
            select(TrendRecordModel.source)
            .where(TrendRecordModel.collected_at >= day_start, TrendRecordModel.collected_at < day_end)
            .distinct()
        )
        sources = [r[0] for r in (await self._session.execute(sources_q)).all()]

        trends = TrendSummary(
            total_scanned=trend_count,
            total_clusters=cluster_count,
            top_topics=top_topics,
            sources_queried=sources,
        )

        concepts_q = (
            select(ConceptModel)
            .where(ConceptModel.created_at >= day_start, ConceptModel.created_at < day_end)
            .order_by(ConceptModel.overall_score.desc())
        )
        concepts_result = (await self._session.execute(concepts_q)).scalars().all()
        concept_summaries = []
        selected_concept = None
        for c in concepts_result:
            strengths = []
            weaknesses = []
            try:
                evals = json.loads(c.evaluations_json) if c.evaluations_json else []
                for ev in evals:
                    strengths.extend(ev.get("strengths", []))
                    weaknesses.extend(ev.get("weaknesses", []))
            except (json.JSONDecodeError, TypeError) as exc:
                logger.warning("Failed to parse evaluations JSON for concept %s: %s", c.id, exc)

            summary = ConceptSummary(
                concept_id=c.id,
                title=c.title,
                overall_score=c.overall_score,
                selected=c.selected,
                key_strengths=strengths[:5],
                key_weaknesses=weaknesses[:5],
            )
            concept_summaries.append(summary)
            if c.selected:
                selected_concept = summary

        jobs_q = (
            select(JobModel)
            .where(JobModel.created_at >= day_start, JobModel.created_at < day_end)
        )
        jobs_result = (await self._session.execute(jobs_q)).scalars().all()

        output_files = []
        failures = []
        total_proc = 0.0
        total_render = 0.0
        for job in jobs_result:
            try:
                result_data = json.loads(job.result_json) if job.result_json else {}
            except (json.JSONDecodeError, TypeError):
                result_data = {}

            for of in result_data.get("output_files", []):
                output_files.append(OutputFileSummary(**of))

            if job.status == "failed":
                failures.append(FailureSummary(
                    stage=job.current_stage,
                    error=job.error or "Unknown error",
                    retries_attempted=job.retry_count,
                    recoverable=job.retry_count < job.max_retries,
                ))

            if job.started_at and job.completed_at:
                elapsed = (job.completed_at - job.started_at).total_seconds()
                total_proc += elapsed
                if job.job_type in ("render_project", "still_generation", "video_generation"):
                    total_render += elapsed

        return MorningReport(
            report_id=report_id,
            date=report_date,
            trends=trends,
            generated_concepts=concept_summaries,
            selected_concept=selected_concept,
            selection_reasoning=selected_concept.key_strengths[0] if selected_concept and selected_concept.key_strengths else "",
            output_files=output_files,
            failures=failures,
            total_processing_time_seconds=round(total_proc, 1),
            total_render_time_seconds=round(total_render, 1),
        )

    async def _research_report(self, request: ReportRequest) -> ResearchReport:
        report_id = str(uuid.uuid4())
        if self._session is None:
            return ResearchReport(report_id=report_id, query=request.project_id or "")

        clusters_q = select(TrendClusterModel).order_by(TrendClusterModel.created_at.desc()).limit(20)
        clusters = (await self._session.execute(clusters_q)).scalars().all()

        trend_count_q = select(func.count()).select_from(TrendRecordModel)
        total_raw = (await self._session.execute(trend_count_q)).scalar() or 0

        sources_q = select(TrendRecordModel.source).distinct()
        sources = [r[0] for r in (await self._session.execute(sources_q)).all()]

        top_clusters = []
        insights = []
        cited_sources = []
        for c in clusters:
            top_clusters.append({
                "topic": c.canonical_topic,
                "score": c.composite_score,
                "momentum": c.momentum,
                "video_adaptability": c.video_adaptability_score,
            })
            try:
                insight = json.loads(c.insight_json) if c.insight_json else {}
                if insight:
                    insights.append(insight)
            except (json.JSONDecodeError, TypeError) as exc:
                logger.warning("Failed to parse insight JSON for cluster %s: %s", c.id, exc)

        return ResearchReport(
            report_id=report_id,
            query=request.project_id or "latest",
            sources_used=sources,
            total_raw_trends=total_raw,
            total_clusters=len(clusters),
            top_clusters=top_clusters,
            insights=insights,
            cited_sources=cited_sources,
        )

    async def _render_report(self, request: ReportRequest) -> RenderReport:
        report_id = str(uuid.uuid4())
        project_id = request.project_id or ""
        job_id = request.job_id or ""

        if self._session is None:
            return RenderReport(report_id=report_id, project_id=project_id, job_id=job_id)

        jobs_q = select(JobModel).where(JobModel.project_id == project_id) if project_id else select(JobModel).limit(50)
        jobs = (await self._session.execute(jobs_q)).scalars().all()

        output_files: list[OutputFileSummary] = []
        failures: list[FailureSummary] = []
        total_shots = 0
        completed_shots = 0
        failed_shots = 0
        total_images = 0
        total_videos = 0
        total_audio = 0
        total_time = 0.0

        for job in jobs:
            stages_q = select(JobStageModel).where(JobStageModel.job_id == job.id)
            stages = (await self._session.execute(stages_q)).scalars().all()

            for stage in stages:
                if stage.stage in ("still_generation", "video_generation", "audio_generation"):
                    total_shots += 1
                    if stage.status == "completed":
                        completed_shots += 1
                        if stage.stage == "still_generation":
                            total_images += 1
                        elif stage.stage == "video_generation":
                            total_videos += 1
                        elif stage.stage == "audio_generation":
                            total_audio += 1
                    elif stage.status == "failed":
                        failed_shots += 1
                        failures.append(FailureSummary(
                            stage=stage.stage,
                            error=stage.error or "Unknown error",
                        ))

                total_time += stage.duration_seconds or 0.0

        return RenderReport(
            report_id=report_id,
            project_id=project_id,
            job_id=job_id,
            total_shots=total_shots,
            completed_shots=completed_shots,
            failed_shots=failed_shots,
            total_images_generated=total_images,
            total_videos_generated=total_videos,
            total_audio_generated=total_audio,
            output_files=output_files,
            failures=failures,
            total_time_seconds=round(total_time, 1),
        )

    async def _lora_training_report(self, request: ReportRequest) -> LoRATrainingReport:
        report_id = str(uuid.uuid4())
        job_id = request.job_id or ""

        if self._session is None:
            return LoRATrainingReport(report_id=report_id, job_id=job_id)

        loras_q = select(LoRAModel).where(LoRAModel.trained_locally == True).order_by(LoRAModel.created_at.desc()).limit(10)
        loras = (await self._session.execute(loras_q)).scalars().all()

        if loras:
            latest = loras[0]
            return LoRATrainingReport(
                report_id=report_id,
                job_id=latest.training_job_id or job_id,
                name=latest.name,
                output_path=latest.path,
                success=True,
            )

        return LoRATrainingReport(report_id=report_id, job_id=job_id)

    async def _generic_report(self, request: ReportRequest) -> MorningReport:
        return await self._morning_report(request)

    def build_morning_report(
        self,
        trends_data: dict[str, Any] | None = None,
        concepts_data: list[dict] | None = None,
        selected_concept: dict | None = None,
        output_files: list[dict] | None = None,
        failures: list[dict] | None = None,
    ) -> MorningReport:
        trends = TrendSummary()
        if trends_data:
            trends = TrendSummary(
                total_scanned=trends_data.get("total_raw_trends", 0),
                total_clusters=trends_data.get("total_clusters", 0),
                top_topics=trends_data.get("top_clusters", []),
                sources_queried=trends_data.get("sources", []),
            )

        concept_summaries = []
        if concepts_data:
            for c in concepts_data:
                concept_summaries.append(ConceptSummary(
                    concept_id=c.get("concept_id", ""),
                    title=c.get("title", ""),
                    overall_score=c.get("overall_score", 0),
                    selected=c.get("selected", False),
                    key_strengths=c.get("strengths", []),
                    key_weaknesses=c.get("weaknesses", []),
                ))

        sel_concept = None
        if selected_concept:
            sel_concept = ConceptSummary(
                concept_id=selected_concept.get("concept_id", ""),
                title=selected_concept.get("title", ""),
                overall_score=selected_concept.get("overall_score", 0),
                selected=True,
            )

        return MorningReport(
            report_id=str(uuid.uuid4()),
            date=datetime.utcnow().strftime("%Y-%m-%d"),
            trends=trends,
            generated_concepts=concept_summaries,
            selected_concept=sel_concept,
            selection_reasoning=selected_concept.get("reasoning", "") if selected_concept else "",
            output_files=[OutputFileSummary(**f) for f in (output_files or [])],
            failures=[FailureSummary(**f) for f in (failures or [])],
        )

    def _to_markdown(self, report: Any) -> str:
        if isinstance(report, MorningReport):
            lines = [
                f"# Morning Report - {report.date}",
                f"\nGenerated: {report.generated_at.isoformat()}",
                f"\n## Trends",
                f"- Scanned: {report.trends.total_scanned}",
                f"- Clusters: {report.trends.total_clusters}",
                f"- Sources: {', '.join(report.trends.sources_queried)}",
            ]
            if report.trends.top_topics:
                lines.append("\n### Top Topics")
                for t in report.trends.top_topics[:5]:
                    topic = t.get("topic", "Unknown") if isinstance(t, dict) else str(t)
                    score = t.get("score", 0) if isinstance(t, dict) else 0
                    lines.append(f"- **{topic}** (score: {score:.2f})")

            if report.selected_concept:
                lines.append(f"\n## Selected Concept: {report.selected_concept.title}")
                lines.append(f"Score: {report.selected_concept.overall_score:.2f}")
                if report.selection_reasoning:
                    lines.append(f"\n> {report.selection_reasoning}")

            if report.generated_concepts:
                lines.append(f"\n## All Concepts ({len(report.generated_concepts)})")
                for c in report.generated_concepts:
                    marker = " **[SELECTED]**" if c.selected else ""
                    lines.append(f"- {c.title} — {c.overall_score:.2f}{marker}")

            if report.output_files:
                lines.append(f"\n## Output Files ({len(report.output_files)})")
                for o in report.output_files:
                    qc = "PASS" if o.qc_passed else "FAIL"
                    lines.append(f"- `{o.path}` [{o.file_type}] QC: {qc}")

            if report.failures:
                lines.append(f"\n## Failures ({len(report.failures)})")
                for f in report.failures:
                    lines.append(f"- **[{f.stage}]** {f.error} (retries: {f.retries_attempted})")

            if report.total_processing_time_seconds:
                lines.append(f"\n---\nTotal processing: {report.total_processing_time_seconds:.0f}s")
                lines.append(f"Total render: {report.total_render_time_seconds:.0f}s")

            return "\n".join(lines)

        if isinstance(report, ResearchReport):
            lines = [
                f"# Research Report",
                f"\nQuery: {report.query}",
                f"Sources: {', '.join(report.sources_used)}",
                f"Raw trends: {report.total_raw_trends} | Clusters: {report.total_clusters}",
            ]
            if report.top_clusters:
                lines.append("\n## Top Clusters")
                for c in report.top_clusters:
                    lines.append(f"- **{c.get('topic', 'N/A')}** (score: {c.get('score', 0):.2f})")
            return "\n".join(lines)

        if isinstance(report, RenderReport):
            lines = [
                f"# Render Report",
                f"\nProject: {report.project_id}",
                f"Shots: {report.completed_shots}/{report.total_shots} completed, {report.failed_shots} failed",
                f"Images: {report.total_images_generated} | Videos: {report.total_videos_generated} | Audio: {report.total_audio_generated}",
            ]
            if report.failures:
                lines.append("\n## Failures")
                for f in report.failures:
                    lines.append(f"- [{f.stage}] {f.error}")
            return "\n".join(lines)

        return json.dumps(report.model_dump(), indent=2, default=str)

    def _to_html(self, report: Any) -> str:
        from jinja2 import Template

        if isinstance(report, MorningReport):
            tmpl = Template(_MORNING_REPORT_HTML)
            return tmpl.render(
                title=f"Morning Report - {report.date}",
                generated_at=report.generated_at.isoformat(),
                trends_scanned=report.trends.total_scanned,
                trends_clusters=report.trends.total_clusters,
                concepts_count=len(report.generated_concepts),
                outputs_count=len(report.output_files),
                failures_count=len(report.failures),
                selected_concept=report.selected_concept,
                selection_reasoning=report.selection_reasoning,
                concepts=report.generated_concepts,
                outputs=report.output_files,
                failures=report.failures,
            )

        tmpl = Template(_REPORT_HTML_GENERIC)
        md_content = self._to_markdown(report)
        title = type(report).__name__.replace("Report", " Report")
        return tmpl.render(title=title, content=md_content)
