"""The public key file that lets Shopify recognize the store feed downloader."""

import base64
import hashlib
import json
from pathlib import Path

NGINX = Path(__file__).resolve().parents[2] / "webui" / "nginx"


def test_key_file_holds_only_valid_public_keys():
    keys = json.loads((NGINX / "web-bot-keys.json").read_text())["keys"]
    assert keys
    for key in keys:
        assert set(key) == {"kty", "crv", "alg", "use", "kid", "x"}  # "d" would be private
        assert len(base64.urlsafe_b64decode(key["x"] + "=")) == 32
        required = {"crv": "Ed25519", "kty": "OKP", "x": key["x"]}
        digest = hashlib.sha256(json.dumps(required, separators=(",", ":")).encode()).digest()
        assert key["kid"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def test_public_site_serves_the_key_file():
    config = (NGINX / "public.conf").read_text()
    assert "location = /.well-known/http-message-signatures-directory" in config
    dockerfile = (NGINX.parent / "Dockerfile.public-frontend").read_text()
    assert "webui/nginx/web-bot-keys.json" in dockerfile
