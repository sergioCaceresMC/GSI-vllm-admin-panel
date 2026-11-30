#!/usr/bin/env python3
"""Reconcile LiteLLM routes from the vLLM Admin catalog."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


SETTINGS = Path("/etc/vllm-admin/settings.json")
CATALOG = SETTINGS.with_name("models.json")
CONFIG = Path("/var/lib/vllm-admin-gateway/routes.yaml")
GATEWAY_UNIT = "vllm-litellm.service"
GATEWAY_PORT = 8000
DEFAULT_PORT = 8001


def render_config(settings, catalog):
    routes = {}
    ports = {GATEWAY_PORT, 8080}

    for config, port in [(settings, DEFAULT_PORT), *((model, model["port"]) for model in catalog.values())]:
        name = config["served_model_name"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
            raise ValueError("Nombre API no válido en el catálogo")
        if name in routes:
            raise ValueError(f"Nombre API duplicado: {name}")
        if type(port) is not int or not 1024 <= port <= 65535 or port in ports:
            raise ValueError(f"Puerto inválido o duplicado para {name}: {port}")
        routes[name] = port
        ports.add(port)

    config = {
        "model_list": [
            {
                "model_name": name,
                "litellm_params": {
                    "model": f"openai/{name}",
                    "api_base": f"http://127.0.0.1:{port}/v1",
                    "api_key": "local",
                },
            }
            for name, port in sorted(routes.items())
        ],
        "general_settings": {
            "custom_auth": "server.authenticate_inference",
            "custom_auth_run_common_checks": True,
            "allow_client_side_credentials": False,
        },
        "router_settings": {"num_retries": 0},
        "litellm_settings": {"telemetry": False},
    }
    # JSON is a subset of YAML. Keep the .yaml extension for LiteLLM.
    return json.dumps(config, indent=2) + "\n"


def write_atomically(path, content):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            os.fchmod(temporary.fileno(), 0o644)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)


def control(action):
    subprocess.run(
        ["/usr/bin/systemctl", action, GATEWAY_UNIT], check=True, timeout=45,
    )


def wait_until_ready():
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with opener.open(f"http://127.0.0.1:{GATEWAY_PORT}/health/liveliness", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError("LiteLLM no respondió a la comprobación de arranque")


def reconcile(content):
    previous = CONFIG.read_text() if CONFIG.exists() else None
    rejected = CONFIG.with_name("rejected.yaml")
    if previous == content:
        rejected.unlink(missing_ok=True)
        return
    if rejected.exists() and rejected.read_text() == content:
        return

    write_atomically(CONFIG, content)
    try:
        control("restart")
        wait_until_ready()
    except (OSError, subprocess.SubprocessError, RuntimeError):
        if previous is None:
            CONFIG.unlink(missing_ok=True)
            control("stop")
        else:
            write_atomically(CONFIG, previous)
            control("restart")
            wait_until_ready()
            write_atomically(rejected, content)
        raise
    rejected.unlink(missing_ok=True)
    print("Rutas de LiteLLM actualizadas", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="valida el catálogo sin aplicar cambios")
    args = parser.parse_args()
    settings = json.loads(SETTINGS.read_text())
    try:
        catalog = json.loads(CATALOG.read_text())
    except FileNotFoundError:
        catalog = {}
    content = render_config(settings, catalog)
    if args.check:
        print("Catálogo válido para LiteLLM")
    else:
        reconcile(content)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, RuntimeError) as error:
        sys.exit(f"Error sincronizando LiteLLM: {error}")
