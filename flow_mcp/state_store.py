"""Lưu trữ trạng thái bền vững (atomic JSON) cho dự án, job, storyboard và checkpoint."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from flow_mcp.models import JobRecord, ProjectRecord, StoryboardSpec, utc_now_iso


class StateStore:
    """Quản lý state.json với ghi nguyên tử để hỗ trợ resume storyboard an toàn."""

    def __init__(self, state_path: Path) -> None:
        self.state_path = Path(state_path)
        self._state: dict[str, Any] = {
            "projects": {},
            "jobs": {},
            "storyboards": {},
            "storyboard_progress": {},
            "downloads": [],
        }
        self.load()

    def load(self) -> None:
        if not self.state_path.exists():
            return
        try:
            raw = self.state_path.read_text(encoding="utf-8")
            if raw.strip():
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    for key in ("projects", "jobs", "storyboards", "storyboard_progress"):
                        if isinstance(loaded.get(key), dict):
                            self._state[key] = loaded[key]
                    if isinstance(loaded.get("downloads"), list):
                        self._state["downloads"] = loaded["downloads"]
        except Exception:
            pass

    def save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.state_path.with_suffix(".json.tmp")
        payload = json.dumps(self._state, ensure_ascii=False, indent=2) + "\n"
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.state_path)

    def upsert_project(self, project: ProjectRecord) -> None:
        self._state["projects"][project.project_id] = project.model_dump()
        self.save()

    def list_projects(self) -> list[dict[str, Any]]:
        return list(self._state["projects"].values())

    def upsert_job(self, job: JobRecord) -> None:
        job.updated_at = utc_now_iso()
        self._state["jobs"][job.job_id] = job.model_dump()
        self.save()

    def get_job(self, job_id: str) -> Optional[JobRecord]:
        raw = self._state["jobs"].get(job_id)
        if not raw:
            return None
        return JobRecord.model_validate(raw)

    def save_storyboard(self, spec: StoryboardSpec) -> None:
        self._state["storyboards"][spec.storyboard_id] = spec.model_dump()
        if spec.storyboard_id not in self._state["storyboard_progress"]:
            self._state["storyboard_progress"][spec.storyboard_id] = {
                "project_url": spec.project_url or "",
                "scenes": {},
                "final_video_path": "",
            }
        self.save()

    def get_storyboard(self, storyboard_id: str) -> Optional[StoryboardSpec]:
        raw = self._state["storyboards"].get(storyboard_id)
        if not raw:
            return None
        return StoryboardSpec.model_validate(raw)

    def get_storyboard_progress(self, storyboard_id: str) -> dict[str, Any]:
        return dict(
            self._state["storyboard_progress"].get(
                storyboard_id, {"project_url": "", "scenes": {}, "final_video_path": ""}
            )
        )

    def update_storyboard_project_url(self, storyboard_id: str, project_url: str) -> None:
        prog = self._state["storyboard_progress"].setdefault(
            storyboard_id, {"project_url": "", "scenes": {}, "final_video_path": ""}
        )
        prog["project_url"] = project_url
        if storyboard_id in self._state["storyboards"]:
            self._state["storyboards"][storyboard_id]["project_url"] = project_url
        self.save()

    def update_scene_progress(
        self,
        storyboard_id: str,
        scene_id: str,
        status: str,
        clip_path: str = "",
        job_id: str = "",
        error: str = "",
    ) -> None:
        prog = self._state["storyboard_progress"].setdefault(
            storyboard_id, {"project_url": "", "scenes": {}, "final_video_path": ""}
        )
        prog["scenes"][scene_id] = {
            "status": status,
            "clip_path": clip_path,
            "job_id": job_id,
            "error": error,
            "updated_at": utc_now_iso(),
        }
        self.save()

    def set_storyboard_final_video(self, storyboard_id: str, final_video_path: str) -> None:
        prog = self._state["storyboard_progress"].setdefault(
            storyboard_id, {"project_url": "", "scenes": {}, "final_video_path": ""}
        )
        prog["final_video_path"] = final_video_path
        self.save()

    def record_download(self, entry: dict[str, Any]) -> None:
        self._state["downloads"].append(entry)
        self.save()
