import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from test_api import CONFIG
from vllm_admin.api import VLLMConfig


ROOT = Path(__file__).resolve().parents[1]


class MemoryModeTests(unittest.TestCase):
    def test_api_and_helper_agree_on_memory_settings(self):
        validate = runpy.run_path(str(ROOT / "scripts/vllm-save-config"))["validate"]
        for options, valid in (
            ({}, True),
            ({"memory_mode": "vram", "cpu_offload_gb": 0}, True),
            ({"memory_mode": "vram_ram", "cpu_offload_gb": 2.5}, True),
            ({"memory_mode": "vram_ram"}, False),
            ({"memory_mode": "vram_ram", "cpu_offload_gb": 0}, False),
            ({"memory_mode": "vram_ram", "cpu_offload_gb": float("inf")}, False),
            ({"memory_mode": "vram", "cpu_offload_gb": 1}, False),
        ):
            with self.subTest(options=options):
                config = {**CONFIG, "auto_start": False, **options}
                if valid:
                    settings = VLLMConfig.model_validate(config).model_dump(exclude_none=True)
                    validate(settings)
                    validate(config)
                else:
                    with self.assertRaises(ValidationError):
                        VLLMConfig.model_validate(config)
                    with self.assertRaises(ValueError):
                        validate(config)

    def test_launcher_uses_instance_port_and_only_offloads_in_hybrid_mode(self):
        launch = runpy.run_path(str(ROOT / "start-vllm.py"))["main"]
        for options, offload in (
            ({}, None),
            ({"memory_mode": "vram", "cpu_offload_gb": 0}, None),
            ({"memory_mode": "vram_ram", "cpu_offload_gb": 2.5}, "2.5"),
        ):
            with self.subTest(options=options):
                data = {"second": {**CONFIG, "port": 8011, **options}}
                with (
                    patch("shutil.which", return_value="/example/vllm"),
                    patch.object(Path, "read_text", return_value=json.dumps(data)),
                    patch("os.execv") as execute,
                ):
                    launch("second")
                args = execute.call_args.args[1]
                self.assertEqual(args[args.index("--port") + 1], "8011")
                if offload is None:
                    self.assertNotIn("--cpu-offload-gb", args)
                else:
                    self.assertEqual(args[args.index("--cpu-offload-gb") + 1], offload)
