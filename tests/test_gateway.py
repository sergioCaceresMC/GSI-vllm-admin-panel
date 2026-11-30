import json
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from test_api import CONFIG


ROOT = Path(__file__).resolve().parents[1]


class GatewaySyncTests(unittest.TestCase):
    def setUp(self):
        self.sync = runpy.run_path(str(ROOT / "gateway/sync.py"))
        self.render = self.sync["render_config"]
        self.reconcile = self.sync["reconcile"]

    def test_routes_are_stable_and_map_names_to_loopback(self):
        catalog = {"gemma3": {**CONFIG, "served_model_name": "gemma", "port": 8010}}
        rendered = self.render(CONFIG, catalog)
        self.assertEqual(
            rendered,
            self.render({**CONFIG, "gpu_memory_utilization": 0.2},
                        {"gemma3": {**catalog["gemma3"], "max_model_len": 100}}),
        )
        self.assertEqual(
            [(entry["model_name"], entry["litellm_params"]["model"],
              entry["litellm_params"]["api_base"]) for entry in json.loads(rendered)["model_list"]],
            [("gemma", "openai/gemma", "http://127.0.0.1:8010/v1"),
             ("local", "openai/local", "http://127.0.0.1:8001/v1")],
        )

    def test_reject_duplicate_names_and_reserved_ports(self):
        with self.assertRaisesRegex(ValueError, "duplicado"):
            self.render(CONFIG, {"second": {**CONFIG, "port": 8010}})
        for port in (8000, 8001, 8080):
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "Puerto"):
                self.render(CONFIG, {"second": {"served_model_name": "second", "port": port}})

    def test_failed_restart_restores_previous_config_and_unchanged_skips_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "routes.yaml"
            path.write_text("previous")
            control = Mock()
            wait = Mock(side_effect=[RuntimeError("not ready"), None])
            with patch.dict(self.reconcile.__globals__,
                            CONFIG=path, control=control, wait_until_ready=wait):
                self.reconcile("previous")
                control.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, "not ready"):
                    self.reconcile("candidate")
                self.reconcile("candidate")
            self.assertEqual(path.read_text(), "previous")
            self.assertEqual([call.args for call in control.call_args_list],
                             [("restart",), ("restart",)])


class GatewayCatalogTests(unittest.TestCase):
    def test_conflicts_are_rejected_for_both_writers_when_enabled(self):
        helper = runpy.run_path(str(ROOT / "scripts/vllm-save-config"))
        manage = helper["manage_model"]
        save = helper["save_primary"]
        config = {**CONFIG, "auto_start": False}
        with TemporaryDirectory() as directory:
            directory = Path(directory)
            settings = directory / "settings.json"
            models = directory / "models.json"
            marker = directory / "gateway.enabled"
            settings.write_text(json.dumps(config))
            models.write_text(json.dumps({"other": {**config, "served_model_name": "other", "port": 8010}}))
            marker.touch()

            with patch.dict(manage.__globals__, CONFIG_PATH=settings, MODELS_PATH=models, GATEWAY_MARKER=marker):
                for port in (8000, 8011):
                    with self.subTest(port=port), self.assertRaises(helper["RequestError"]) as error:
                        manage({"action": "create", "id": "second", "reserved_ports": [],
                                "config": {**config, "port": port}})
                    self.assertEqual(error.exception.code, 4)
                with self.assertRaises(helper["RequestError"]) as error:
                    save({**config, "served_model_name": "other"})
                self.assertEqual(error.exception.code, 4)

            self.assertEqual(json.loads(settings.read_text()), config)
            self.assertEqual(set(json.loads(models.read_text())), {"other"})
