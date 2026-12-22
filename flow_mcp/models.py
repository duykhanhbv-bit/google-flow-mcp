"""Các Pydantic model dùng chung trong hệ thống MCP Google Flow."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class GenerationMode(str, Enum):
    TEXT_TO_VIDEO = "text_to_video"
    FRAMES_TO_VIDEO = "frames_to_video"
    INGREDIENTS_TO_VIDEO = "ingredients_to_video"


class AspectRatio(str, Enum):
    RATIO_16_9 = "16:9"
    RATIO_9_16 = "9:16"
    RATIO_1_1 = "1:1"


class AuthState(str, Enum):
    AUTHENTICATED = "authenticated"
    LOGIN_REQUIRED = "login_required"
    CAPTCHA_REQUIRED = "captcha_required"
    CREDIT_EXHAUSTED = "credit_exhausted"
    NOT_CONNECTED = "not_connected"
    UNKNOWN = "unknown"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ACTION_REQUIRED = "action_required"


class AssetSpec(BaseModel):
    asset_id: str = Field(..., min_length=1)
    file_path: str = Field(..., min_length=1)
    role: str = Field(default="ingredient")


class SceneSpec(BaseModel):
    scene_id: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    mode: GenerationMode = Field(default=GenerationMode.TEXT_TO_VIDEO)
    aspect_ratio: AspectRatio = Field(default=AspectRatio.RATIO_16_9)
    model: Optional[str] = None
    first_frame_path: Optional[str] = None
    last_frame_path: Optional[str] = None
    ingredient_paths: list[str] = Field(default_factory=list)
    extend_prompt: Optional[str] = None
    add_to_scene: bool = False
    timeout_sec: int = Field(default=300, ge=5, le=1800)


class AudioMixSpec(BaseModel):
    voiceover_path: Optional[str] = None
    bgm_path: Optional[str] = None
    bgm_volume: float = Field(default=0.18, ge=0.0, le=1.0)
    subtitles_srt_path: Optional[str] = None
    crossfade_sec: float = Field(default=0.4, ge=0.0, le=3.0)
    target_width: int = Field(default=1280, ge=128, le=3840)
    target_height: int = Field(default=720, ge=128, le=2160)
    target_fps: int = Field(default=24, ge=12, le=60)


class StoryboardSpec(BaseModel):
    storyboard_id: str = Field(..., min_length=1)
    title: str = Field(default="Untitled Storyboard")
    project_name: Optional[str] = None
    project_url: Optional[str] = None
    assets: list[AssetSpec] = Field(default_factory=list)
    scenes: list[SceneSpec] = Field(..., min_length=1)
    audio_mix: AudioMixSpec = Field(default_factory=AudioMixSpec)


class JobRecord(BaseModel):
    job_id: str
    job_type: str
    status: JobStatus = JobStatus.QUEUED
    prompt: str = ""
    mode: str = ""
    project_url: str = ""
    media_urls: list[str] = Field(default_factory=list)
    local_paths: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    auth_state: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class ProjectRecord(BaseModel):
    project_id: str
    name: str
    url: str
    created_at: str = Field(default_factory=utc_now_iso)


class MediaProbeResult(BaseModel):
    file_path: str
    exists: bool
    size_bytes: int = 0
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    has_video: bool = False
    has_audio: bool = False


class ToolResult(BaseModel):
    ok: bool
    status: str = "ok"
    message: str = ""
    auth_state: Optional[str] = None
    screenshot_path: Optional[str] = None
    data: dict[str, Any] = Field(default_factory=dict)

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)
