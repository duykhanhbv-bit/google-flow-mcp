"""Điều phối chạy Storyboard nhiều cảnh với checkpoint/resume và hậu kỳ FFmpeg."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from flow_mcp.config import FlowConfig
from flow_mcp.flow_controller import FlowController
from flow_mcp.models import StoryboardSpec, ToolResult
from flow_mcp.state_store import StateStore
from flow_mcp.video_assembler import assemble_video


class StoryboardOrchestrator:
    """Chạy trọn quy trình dựng video từ Storyboard JSON có hỗ trợ checkpoint/resume."""

    def __init__(self, config: FlowConfig, controller: FlowController, store: StateStore) -> None:
        self.config = config
        self.controller = controller
        self.store = store

    def save_storyboard(self, storyboard_json: str) -> ToolResult:
        try:
            payload = json.loads(storyboard_json)
            spec = StoryboardSpec.model_validate(payload)
        except Exception as exc:
            return ToolResult(ok=False, status="error", message=f"Storyboard JSON không hợp lệ: {exc}")

        self.store.save_storyboard(spec)
        return ToolResult(
            ok=True,
            status="ok",
            message=f"Đã lưu storyboard '{spec.storyboard_id}' ({len(spec.scenes)} cảnh).",
            data={"storyboard_id": spec.storyboard_id, "scene_count": len(spec.scenes)},
        )

    async def run_storyboard(
        self,
        storyboard_id: str,
        start_scene: int = 0,
        end_scene: Optional[int] = None,
        auto_assemble: bool = True,
        stop_on_error: bool = True,
    ) -> ToolResult:
        spec = self.store.get_storyboard(storyboard_id)
        if spec is None:
            return ToolResult(
                ok=False,
                status="not_found",
                message=f"Không tìm thấy storyboard_id='{storyboard_id}'. Hãy gọi flow_save_storyboard trước.",
            )

        progress = self.store.get_storyboard_progress(storyboard_id)
        project_url = progress.get("project_url") or spec.project_url
        if not project_url:
            proj_res = await self.controller.create_project(name=spec.project_name or spec.title)
            if not proj_res.ok:
                return proj_res
            project_url = proj_res.data.get("project", {}).get("url", "")
            if project_url:
                self.store.update_storyboard_project_url(storyboard_id, project_url)

        sb_out_dir = self.config.output_dir / storyboard_id
        sb_out_dir.mkdir(parents=True, exist_ok=True)

        total = len(spec.scenes)
        last_idx = total - 1 if end_scene is None else min(end_scene, total - 1)
        completed_clips: list[str] = []
        scene_reports: list[dict] = []

        for idx in range(0, total):
            scene = spec.scenes[idx]
            existing = progress.get("scenes", {}).get(scene.scene_id, {})
            existing_clip = existing.get("clip_path", "")
            if existing.get("status") == "completed" and existing_clip and Path(existing_clip).exists():
                completed_clips.append(existing_clip)
                scene_reports.append({"scene_id": scene.scene_id, "status": "resumed_cached", "clip_path": existing_clip})
                continue

            if idx < start_scene or idx > last_idx:
                continue

            gen_res = await self.controller.generate_video(
                prompt=scene.prompt,
                mode=scene.mode.value,
                model=scene.model,
                aspect_ratio=scene.aspect_ratio.value,
                first_frame_path=scene.first_frame_path,
                last_frame_path=scene.last_frame_path,
                ingredient_paths=scene.ingredient_paths,
                wait=True,
                timeout_sec=scene.timeout_sec,
            )
            if not gen_res.ok:
                self.store.update_scene_progress(
                    storyboard_id, scene.scene_id, status=gen_res.status, error=gen_res.message
                )
                if gen_res.status == "action_required" or stop_on_error:
                    return ToolResult(
                        ok=False,
                        status=gen_res.status,
                        auth_state=gen_res.auth_state,
                        screenshot_path=gen_res.screenshot_path,
                        message=f"Dừng tại cảnh '{scene.scene_id}': {gen_res.message}",
                        data={"storyboard_id": storyboard_id, "scene_reports": scene_reports, "failed_scene": scene.scene_id},
                    )
                scene_reports.append({"scene_id": scene.scene_id, "status": "failed", "error": gen_res.message})
                continue

            job_id = gen_res.data.get("job", {}).get("job_id", "")

            if scene.extend_prompt:
                ext_res = await self.controller.scene_action(
                    action="extend", prompt=scene.extend_prompt, timeout_sec=scene.timeout_sec
                )
                if not ext_res.ok and (ext_res.status == "action_required" or stop_on_error):
                    self.store.update_scene_progress(
                        storyboard_id, scene.scene_id, status=ext_res.status, job_id=job_id, error=ext_res.message
                    )
                    return ext_res

            if scene.add_to_scene:
                await self.controller.scene_action(action="add_to_scene")

            clip_name = f"scene_{idx + 1:02d}_{scene.scene_id}.mp4"
            dl_res = await self.controller.download_media(
                target="latest_clip",
                output_dir=str(sb_out_dir),
                filename=clip_name,
            )
            if not dl_res.ok:
                self.store.update_scene_progress(
                    storyboard_id, scene.scene_id, status="failed", job_id=job_id, error=dl_res.message
                )
                if stop_on_error:
                    return dl_res
                scene_reports.append({"scene_id": scene.scene_id, "status": "download_failed", "error": dl_res.message})
                continue

            saved_clip = dl_res.data["saved_path"]
            self.store.update_scene_progress(
                storyboard_id, scene.scene_id, status="completed", clip_path=saved_clip, job_id=job_id
            )
            completed_clips.append(saved_clip)
            scene_reports.append(
                {
                    "scene_id": scene.scene_id,
                    "status": "completed",
                    "clip_path": saved_clip,
                    "probe": dl_res.data.get("probe"),
                }
            )

        assembly_info = None
        if auto_assemble and completed_clips:
            final_path = sb_out_dir / f"{storyboard_id}_final_v1.0.mp4"
            mix = spec.audio_mix
            assembly_info = assemble_video(
                clip_paths=completed_clips,
                output_path=str(final_path),
                voiceover_path=mix.voiceover_path,
                bgm_path=mix.bgm_path,
                bgm_volume=mix.bgm_volume,
                subtitles_srt_path=mix.subtitles_srt_path,
                crossfade_sec=mix.crossfade_sec,
                target_width=mix.target_width,
                target_height=mix.target_height,
                target_fps=mix.target_fps,
            )
            self.store.set_storyboard_final_video(storyboard_id, str(final_path))

        return ToolResult(
            ok=True,
            status="completed",
            message=f"Đã hoàn thành storyboard '{storyboard_id}' với {len(completed_clips)} cảnh.",
            data={
                "storyboard_id": storyboard_id,
                "project_url": project_url,
                "scene_reports": scene_reports,
                "completed_clips": completed_clips,
                "assembly": assembly_info,
            },
        )
