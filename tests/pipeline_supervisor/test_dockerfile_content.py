import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "webui" / "Dockerfile.pipeline"


def test_dockerfile_exists():
    assert DOCKERFILE.exists()


def test_dockerfile_installs_git_and_rsync():
    text = DOCKERFILE.read_text()
    assert "git" in text and "rsync" in text


def test_pyproject_has_prometheus_client():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    assert any(d.startswith("prometheus_client") for d in deps)


def test_pipeline_image_has_curl_for_store_feeds():
    dockerfile = Path(__file__).resolve().parents[2] / "webui" / "Dockerfile.pipeline"
    install = dockerfile.read_text().split("apt-get install", 1)[1].split("&&", 1)[0]
    assert "curl" in install.split()
