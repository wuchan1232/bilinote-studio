"""The container images are not built in CI; check the parts that broke silently before."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", ["backend/Dockerfile", "backend/Dockerfile.gpu", "Dockerfile.complete"])
def test_images_install_the_assistant_dependencies(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "./backend/requirements-agent.txt" in text
    assert "-r requirements.txt -r requirements-agent.txt" in text


@pytest.mark.parametrize("name", ["BillNote_frontend/Dockerfile", "Dockerfile.complete"])
def test_web_builds_use_absolute_asset_paths(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert text.index("ENV DOCKER_BUILD=1") < text.index("RUN pnpm run build")
    assert "process.env.DOCKER_BUILD ? '/'" in (ROOT / "BillNote_frontend/vite.config.ts").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["default.conf", "standalone.conf"])
def test_proxy_waits_for_long_requests(name):
    text = (ROOT / "nginx" / name).read_text(encoding="utf-8")
    api = text.split("location /api/ {")[1].split("}")[0]
    assert "proxy_read_timeout 1800s;" in api
