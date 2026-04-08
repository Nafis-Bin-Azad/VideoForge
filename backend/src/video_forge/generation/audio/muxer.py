from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path

from video_forge.core.schemas.audio import MuxRequest, MuxResult

logger = logging.getLogger(__name__)


def _run_ffmpeg(cmd: list[str], timeout: int = 120) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return -1, "", "FFmpeg executable not found"
    except subprocess.TimeoutExpired:
        return -2, "", "FFmpeg timed out"
    except Exception as e:
        return -3, "", str(e) or type(e).__name__


class FFmpegMuxer:

    async def convert_to_mp4(self, input_path: str, output_path: str) -> MuxResult:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            "ffmpeg", "-y", "-i", input_path,
            "-c:v", "libx264", "-preset", "fast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-an",
            str(out),
        ]

        rc, _, stderr = await asyncio.to_thread(_run_ffmpeg, cmd)
        if rc != 0:
            logger.error("Conversion to mp4 failed for %s: %s", input_path, stderr[:500])
            return MuxResult(error=f"Conversion failed (rc={rc}): {stderr[:300]}")

        duration = await self._probe_duration(str(out))
        return MuxResult(
            output_path=str(out),
            duration_seconds=duration,
            file_size_bytes=out.stat().st_size if out.exists() else 0,
        )

    async def ensure_mp4(self, video_path: str) -> str:
        if not video_path or not Path(video_path).name:
            raise ValueError(f"ensure_mp4 received invalid video_path: {video_path!r}")
        ext = Path(video_path).suffix.lower()
        if ext == ".mp4":
            return video_path
        mp4_path = str(Path(video_path).with_suffix(".mp4"))
        if Path(mp4_path).exists() and Path(mp4_path).stat().st_size > 0:
            return mp4_path
        logger.info("Converting %s -> mp4 for muxing compatibility", video_path)
        result = await self.convert_to_mp4(video_path, mp4_path)
        if result.error:
            logger.warning("Conversion failed, using original: %s", result.error)
            return video_path
        return result.output_path

    async def mux(self, request: MuxRequest) -> MuxResult:
        if not request.video_path or not Path(request.video_path).name:
            return MuxResult(error=f"Empty or invalid video_path: {request.video_path!r}")
        if not Path(request.video_path).exists():
            return MuxResult(error=f"Video not found: {request.video_path}")

        video_path = await self.ensure_mp4(request.video_path)

        output_path = Path(request.output_path)
        if output_path.suffix.lower() != ".mp4":
            output_path = output_path.with_suffix(".mp4")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = self._build_command(video_path, request.audio_path, request.subtitle_path, str(output_path))
        logger.info("Mux cmd: %s", " ".join(cmd[:6]) + " ...")

        rc, _, stderr = await asyncio.to_thread(_run_ffmpeg, cmd)
        if rc != 0:
            if output_path.exists() and output_path.stat().st_size > 0:
                logger.warning("FFmpeg mux returned rc=%d but output exists (%d bytes) - treating as success", rc, output_path.stat().st_size)
            else:
                last_lines = "\n".join(stderr.strip().splitlines()[-10:])
                logger.error("FFmpeg mux failed (rc=%d): %s", rc, last_lines)
                return MuxResult(error=f"FFmpeg mux failed (rc={rc}): {last_lines[:500]}")

        if not output_path.exists() or output_path.stat().st_size == 0:
            return MuxResult(error="Mux produced empty or missing output file")

        file_size = output_path.stat().st_size
        duration = await self._probe_duration(str(output_path))

        audio_was_muxed = bool(
            request.audio_path and Path(request.audio_path).exists()
        )
        return MuxResult(
            output_path=str(output_path),
            duration_seconds=duration,
            file_size_bytes=file_size,
            has_audio=audio_was_muxed,
            has_subtitles=request.subtitle_path is not None,
        )

    def _build_command(
        self,
        video_path: str,
        audio_path: str | None,
        subtitle_path: str | None,
        output_path: str,
    ) -> list[str]:
        cmd = ["ffmpeg", "-y", "-i", video_path]

        has_audio = audio_path and Path(audio_path).exists()
        has_subs = subtitle_path and Path(subtitle_path).exists()

        if has_audio:
            cmd.extend(["-i", audio_path])

        if has_subs:
            # Burn subtitles into the video stream so they are always visible.
            # FFmpeg's subtitles filter needs forward-slashed, colon-escaped paths.
            escaped = str(Path(subtitle_path).resolve()).replace("\\", "/").replace(":", "\\:")
            cmd.extend([
                "-vf", f"subtitles='{escaped}':force_style='FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2'",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p",
            ])
        else:
            cmd.extend(["-c:v", "copy"])

        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            cmd.extend(["-c:a", "copy"])

        cmd.extend(["-map", "0:v"])
        if has_audio:
            cmd.extend(["-map", "1:a"])
        else:
            cmd.extend(["-map", "0:a?"])

        cmd.append(output_path)
        return cmd

    async def _probe_video_dimensions(self, path: str) -> tuple[int, int]:
        """Return (width, height) of the first video stream, or (0, 0) on failure."""
        import re
        try:
            _, _, stderr = await asyncio.to_thread(
                _run_ffmpeg,
                ["ffmpeg", "-i", path, "-f", "null", "-"],
                timeout=15,
            )
            m = re.search(r"Video:.*?(\d{3,5})x(\d{3,5})", stderr)
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception as exc:
            logger.warning("Dimension probe failed for %s: %s", path, exc)
        return 0, 0

    async def concatenate_videos(self, video_paths: list[str], output_path: str) -> MuxResult:
        if not video_paths:
            return MuxResult(error="No videos to concatenate")

        if len(video_paths) == 1:
            mp4 = await self.ensure_mp4(video_paths[0])
            return MuxResult(
                output_path=mp4,
                duration_seconds=await self._probe_duration(mp4),
                file_size_bytes=Path(mp4).stat().st_size if Path(mp4).exists() else 0,
            )

        mp4_paths: list[str] = []
        for vp in video_paths:
            mp4_paths.append(await self.ensure_mp4(vp))

        output = Path(output_path)
        if output.suffix.lower() != ".mp4":
            output = output.with_suffix(".mp4")
        output.parent.mkdir(parents=True, exist_ok=True)

        list_file = output.parent / f"{output.stem}_concat.txt"
        try:
            with open(list_file, "w", encoding="utf-8") as f:
                for vp in mp4_paths:
                    resolved = str(Path(vp).resolve()).replace("\\", "/")
                    f.write(f"file '{resolved}'\n")

            cmd = [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", str(list_file), "-c", "copy", str(output),
            ]
            logger.info("Concat (stream-copy) cmd: %s", " ".join(cmd[:8]) + " ...")

            rc, _, stderr = await asyncio.to_thread(_run_ffmpeg, cmd)
            if rc == 0 and output.exists() and output.stat().st_size > 0:
                duration = await self._probe_duration(str(output))
                return MuxResult(
                    output_path=str(output),
                    duration_seconds=duration,
                    file_size_bytes=output.stat().st_size,
                )

            # Log the full stderr so resolution/codec mismatches are diagnosable.
            last_lines = "\n".join(stderr.strip().splitlines()[-20:])
            logger.warning(
                "Concat stream-copy failed (rc=%d) — will re-encode to common resolution.\n%s",
                rc, last_lines,
            )
            if output.exists():
                output.unlink(missing_ok=True)

            # Fallback: re-encode every clip to the first clip's resolution so
            # all streams become compatible before a second concat attempt.
            ref_w, ref_h = await self._probe_video_dimensions(mp4_paths[0])
            if ref_w == 0 or ref_h == 0:
                return MuxResult(error=f"Concat stream-copy failed and resolution probe failed. Last FFmpeg output: {last_lines[:400]}")

            reencoded: list[str] = []
            for idx, vp in enumerate(mp4_paths):
                reenc_path = str(output.parent / f"_reenc_{idx:03d}.mp4")
                reenc_cmd = [
                    "ffmpeg", "-y", "-i", vp,
                    "-vf", f"scale={ref_w}:{ref_h}",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k",
                    reenc_path,
                ]
                rc2, _, se2 = await asyncio.to_thread(_run_ffmpeg, reenc_cmd, 600)
                if rc2 != 0 or not Path(reenc_path).exists():
                    return MuxResult(error=f"Re-encode of clip {idx} failed (rc={rc2}): {se2[:300]}")
                reencoded.append(reenc_path)

            list_file2 = output.parent / f"{output.stem}_concat2.txt"
            try:
                with open(list_file2, "w", encoding="utf-8") as f:
                    for vp in reencoded:
                        resolved = str(Path(vp).resolve()).replace("\\", "/")
                        f.write(f"file '{resolved}'\n")

                cmd2 = [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", str(list_file2), "-c", "copy", str(output),
                ]
                logger.info("Concat (re-encode fallback) cmd: %s", " ".join(cmd2[:8]) + " ...")
                rc3, _, se3 = await asyncio.to_thread(_run_ffmpeg, cmd2)
                if rc3 != 0 or not output.exists() or output.stat().st_size == 0:
                    return MuxResult(error=f"Concat fallback failed (rc={rc3}): {se3[:300]}")

                duration = await self._probe_duration(str(output))
                return MuxResult(
                    output_path=str(output),
                    duration_seconds=duration,
                    file_size_bytes=output.stat().st_size,
                )
            finally:
                list_file2.unlink(missing_ok=True)
                for rp in reencoded:
                    Path(rp).unlink(missing_ok=True)

        except Exception as e:
            err_msg = str(e) or type(e).__name__
            logger.error("Concat exception: %s", err_msg, exc_info=True)
            return MuxResult(error=f"Concat exception: {err_msg}")
        finally:
            list_file.unlink(missing_ok=True)

    async def build_audio_timeline(
        self, timeline: list[dict], output_path: str,
    ) -> str | None:
        clips_with_offsets = []
        for entry in timeline:
            # Support both key names: handlers write "native_audio_path" while older
            # code may write "audio_path". Fall through to whichever exists.
            audio_path = entry.get("audio_path") or entry.get("native_audio_path") or ""
            if audio_path and Path(audio_path).exists():
                clips_with_offsets.append((entry["start_time"], audio_path))

        if not clips_with_offsets:
            return None

        if len(clips_with_offsets) == 1:
            return clips_with_offsets[0][1]

        filter_parts = []
        input_args = []
        for i, (offset, clip_path) in enumerate(clips_with_offsets):
            input_args.extend(["-i", clip_path])
            delay_ms = int(offset * 1000)
            filter_parts.append(f"[{i}:a]adelay={delay_ms}|{delay_ms}[a{i}]")

        mix_inputs = "".join(f"[a{i}]" for i in range(len(clips_with_offsets)))
        filter_parts.append(f"{mix_inputs}amix=inputs={len(clips_with_offsets)}:duration=longest[out]")
        filter_complex = ";".join(filter_parts)

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        cmd = ["ffmpeg", "-y"] + input_args + [
            "-filter_complex", filter_complex,
            "-map", "[out]",
            "-c:a", "aac", "-b:a", "192k",
            output_path,
        ]

        rc, _, stderr = await asyncio.to_thread(_run_ffmpeg, cmd)
        if rc != 0:
            logger.warning("Audio timeline build failed (rc=%d): %s", rc, stderr[:300])
            return None
        logger.info("Built audio timeline: %s", output_path)
        return output_path

    async def _probe_duration(self, path: str) -> float:
        import re
        try:
            _, _, stderr = await asyncio.to_thread(
                _run_ffmpeg,
                ["ffmpeg", "-i", path, "-f", "null", "-"],
                timeout=15,
            )
            m = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2})\.(\d+)", stderr)
            if not m:
                return 0.0
            h, mn, s, frac = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
            return h * 3600 + mn * 60 + s + float(f"0.{frac}")
        except Exception as exc:
            logger.warning("Duration probe failed for %s: %s", path, exc)
            return 0.0
