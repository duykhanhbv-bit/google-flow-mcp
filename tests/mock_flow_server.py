"""Mock Google Flow SPA server (aiohttp + FFmpeg fixtures thật) phục vụ test E2E."""

from __future__ import annotations

import asyncio
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Optional

from aiohttp import web
from PIL import Image


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def create_fixture_media(fixture_dir: Path) -> dict[str, Path]:
    """Tạo fixture video có tiếng (1280x720), video câm (720x1280), và ảnh PNG thật."""
    fixture_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Cần ffmpeg trong PATH để tạo fixture test.")

    clip_audio = fixture_dir / "clip_with_audio_720p.mp4"
    clip_silent = fixture_dir / "clip_silent_portrait.mp4"
    bgm_audio = fixture_dir / "bgm.wav"
    ref_image = fixture_dir / "character_ref.png"

    if not clip_audio.exists():
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=1280x720:rate=24:duration=2",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(clip_audio),
            ],
            check=True,
            capture_output=True,
        )

    if not clip_silent.exists():
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=navy:size=720x1280:rate=24:duration=2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(clip_silent),
            ],
            check=True,
            capture_output=True,
        )

    if not bgm_audio.exists():
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:sample_rate=48000:duration=3",
                str(bgm_audio),
            ],
            check=True,
            capture_output=True,
        )

    if not ref_image.exists():
        img = Image.new("RGB", (320, 180), color=(35, 95, 160))
        img.save(ref_image, format="PNG")

    return {
        "clip_audio": clip_audio,
        "clip_silent": clip_silent,
        "bgm_audio": bgm_audio,
        "ref_image": ref_image,
    }


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Google Flow Mock</title></head>
<body>
  <h1>Google Flow Studio (Mock)</h1>
  <button data-testid="new-project" onclick="createProject()">New project</button>
  <div id="projects">
    <a href="/project/demo-1" data-testid="project-card" data-project-id="demo-1">Demo Project</a>
  </div>
  <script>
    function createProject() {
      const id = 'proj-' + Math.floor(Math.random() * 10000);
      window.location.href = '/project/' + id;
    }
  </script>
</body>
</html>
"""

PROJECT_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Google Flow Project</title></head>
<body>
  <h1>Project Workspace</h1>
  <input data-testid="project-title-input" placeholder="Project name" value="Untitled" />
  <div role="tablist">
    <button role="tab" data-testid="mode-text-to-video" onclick="setMode('text_to_video')">Text to Video</button>
    <button role="tab" data-testid="mode-frames-to-video" onclick="setMode('frames_to_video')">Frames to Video</button>
    <button role="tab" data-testid="mode-ingredients-to-video" onclick="setMode('ingredients_to_video')">Ingredients to Video</button>
    <button role="tab" data-testid="mode-image" onclick="setMode('image')">Create Image</button>
    <button role="tab" data-testid="scene-builder-tab" onclick="openSceneBuilder()">Scene Builder</button>
  </div>
  <div>
    <select data-testid="aspect-ratio-selector" name="aspect_ratio">
      <option value="16:9">16:9</option>
      <option value="9:16">9:16</option>
      <option value="1:1">1:1</option>
    </select>
    <input type="file" data-testid="upload-input" id="uploadInput" onchange="handleUpload(this)" />
    <span id="uploadStatus"></span>
  </div>
  <div>
    <textarea data-testid="prompt-input" placeholder="Describe your scene"></textarea>
    <button data-testid="generate-btn" onclick="triggerGenerate()">Generate</button>
  </div>
  <div id="results"></div>
  <div id="scenePanel" style="display:none; margin-top:16px;">
    <h2>Scene Builder Timeline</h2>
    <button data-testid="add-to-scene" onclick="addToScene()">Add to scene</button>
    <button data-testid="extend-clip" onclick="extendClip()">Extend</button>
    <button data-testid="jump-to" onclick="jumpTo()">Jump to</button>
    <a data-testid="export-scene" href="/media/clip_audio.mp4" download="scene_export.mp4">Export</a>
    <div id="sceneStatus"></div>
  </div>
  <script>
    let currentMode = 'text_to_video';
    let genCounter = 0;
    function setMode(m) { currentMode = m; }
    function handleUpload(inp) {
      if (inp.files && inp.files.length > 0) {
        document.getElementById('uploadStatus').textContent = 'Uploaded: ' + inp.files[0].name;
      }
    }
    function openSceneBuilder() {
      document.getElementById('scenePanel').style.display = 'block';
    }
    function triggerGenerate() {
      genCounter += 1;
      const idx = genCounter;
      setTimeout(() => {
        const container = document.getElementById('results');
        if (currentMode === 'image') {
          const wrap = document.createElement('div');
          wrap.setAttribute('data-testid', 'generated-image');
          const img = document.createElement('img');
          img.src = '/media/ref.png?gen=' + idx;
          wrap.appendChild(img);
          container.appendChild(wrap);
        } else {
          const wrap = document.createElement('div');
          wrap.setAttribute('data-testid', 'generated-video');
          const vid = document.createElement('video');
          vid.src = (idx % 2 === 1 ? '/media/clip_audio.mp4?gen=' : '/media/clip_silent.mp4?gen=') + idx;
          vid.controls = true;
          const dl = document.createElement('a');
          dl.setAttribute('data-testid', 'download-clip');
          dl.href = vid.src;
          dl.download = 'flow_clip_' + idx + '.mp4';
          dl.textContent = 'Download';
          wrap.appendChild(vid);
          wrap.appendChild(dl);
          container.appendChild(wrap);
          document.getElementById('scenePanel').style.display = 'block';
        }
      }, 250);
    }
    function addToScene() {
      document.getElementById('sceneStatus').textContent = 'Added clip to scene';
    }
    function extendClip() {
      genCounter += 1;
      const idx = genCounter;
      setTimeout(() => {
        const container = document.getElementById('results');
        const vid = document.createElement('video');
        vid.src = '/media/clip_audio.mp4?extend=' + idx;
        container.appendChild(vid);
        document.getElementById('sceneStatus').textContent = 'Extended clip';
      }, 200);
    }
    function jumpTo() {
      extendClip();
    }
  </script>
</body>
</html>
"""

CAPTCHA_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Security Check</title></head>
<body>
  <div data-captcha-gate="true">
    <h1>Verify you are human</h1>
    <p>Please complete the security check before continuing.</p>
  </div>
</body>
</html>
"""

LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Sign in</title></head>
<body>
  <div data-login-gate="true">
    <h1>Sign in</h1>
    <p>Sign in with your Google Account to continue.</p>
    <a data-testid="signin-link" href="/auth/google?continue=/">Sign in with Google</a>
  </div>
</body>
</html>
"""

ABOUT_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Google Flow - AI Creative Studio</title></head>
<body>
  <h1>Google Flow</h1>
  <p>Your AI creative studio built with Google's advanced generative models.</p>
  <button>Create with Google Flow</button>
</body>
</html>
"""


class MockFlowServer:
    """Chạy Mock Google Flow SPA trên 127.0.0.1:<port>."""

    def __init__(self, fixture_dir: Path, port: Optional[int] = None) -> None:
        self.fixture_dir = fixture_dir
        self.port = port or find_free_port()
        self.fixtures = create_fixture_media(fixture_dir)
        self._runner: Optional[web.AppRunner] = None
        self._site: Optional[web.TCPSite] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self) -> str:
        app = web.Application()
        app.router.add_get("/", self._dashboard)
        app.router.add_get("/project/{project_id}", self._project)
        app.router.add_get("/captcha-gate", self._captcha)
        app.router.add_get("/login-gate", self._login)
        app.router.add_get("/about", self._about)
        app.router.add_get("/media/clip_audio.mp4", self._serve_clip_audio)
        app.router.add_get("/media/clip_silent.mp4", self._serve_clip_silent)
        app.router.add_get("/media/ref.png", self._serve_image)

        self._runner = web.AppRunner(app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, "127.0.0.1", self.port)
        await self._site.start()
        return self.base_url

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _dashboard(self, _req: web.Request) -> web.Response:
        return web.Response(text=DASHBOARD_HTML, content_type="text/html")

    async def _project(self, _req: web.Request) -> web.Response:
        return web.Response(text=PROJECT_HTML, content_type="text/html")

    async def _captcha(self, _req: web.Request) -> web.Response:
        return web.Response(text=CAPTCHA_HTML, content_type="text/html")

    async def _login(self, req: web.Request) -> web.Response:
        if req.cookies.get("flow_session") == "valid_user":
            raise web.HTTPFound("/")
        return web.Response(text=LOGIN_HTML, content_type="text/html")

    async def _about(self, _req: web.Request) -> web.Response:
        return web.Response(text=ABOUT_HTML, content_type="text/html")

    async def _serve_clip_audio(self, _req: web.Request) -> web.FileResponse:
        return web.FileResponse(self.fixtures["clip_audio"])

    async def _serve_clip_silent(self, _req: web.Request) -> web.FileResponse:
        return web.FileResponse(self.fixtures["clip_silent"])

    async def _serve_image(self, _req: web.Request) -> web.FileResponse:
        return web.FileResponse(self.fixtures["ref_image"])
