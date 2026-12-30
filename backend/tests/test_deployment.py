"""Проверки параметров сборки и запуска.
Читают только файлы проекта, Docker для этого не нужен.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_container_settings():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    for service in services.values():
        assert service["mem_limit"] and service["cpus"] > 0
        assert "no-new-privileges:true" in service["security_opt"]
        assert "ALL" in service["cap_drop"]
    app = services["app"]
    assert app["ports"][0].startswith("${APP_BIND_IP:-172.")
    assert "*" not in app["environment"]["FORWARDED_ALLOW_IPS"]


def test_image_versions():
    for file in ("Dockerfile", "docker-compose.yml", "docker-compose.https.yml"):
        images = re.findall(
            r"^\s*(?:FROM |image: |COPY --from=)(\S+)", (ROOT / file).read_text(), re.MULTILINE
        )
        assert images
        for image in images:
            assert image == "frontend" or re.search(r"@sha256:[a-f0-9]{64}$", image)
