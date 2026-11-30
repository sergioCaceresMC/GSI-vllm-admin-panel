import json
import os
import runpy
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from httpx import ASGITransport, AsyncClient

from main import app
from test_api import CONFIG
from vllm_admin import adapters


class ModelApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)

    async def test_list_includes_legacy_and_additional_models(self):
        with (
            patch.dict(os.environ, {"VLLM_PORT": "8010"}),
            patch.object(adapters, "read_config", return_value=CONFIG),
            patch.object(adapters, "read_models", return_value={"second": {**CONFIG, "port": 8011}}),
        ):
            response = await self.client.get("/api/models")
        self.assertEqual([(entry["id"], entry["port"]) for entry in response.json()],
                         [("default", 8010), ("second", 8011)])

    async def test_actions_probe_the_selected_port(self):
        result = CompletedProcess([], 0, '{"active_state":"active","port":8011}')
        with (
            patch.object(adapters, "manage_model", return_value=result) as manage,
            patch.object(adapters, "health_ready", return_value=True) as health,
        ):
            response = await self.client.post("/api/models/second/actions", json={"action": "restart"})
        self.assertEqual(response.json(), {"state": "ready", "running": True, "ready": True})
        manage.assert_called_once_with("second", "restart")
        health.assert_called_once_with(8011)

    async def test_helper_errors_and_invalid_actions(self):
        with patch.object(adapters, "manage_model") as manage:
            invalid = await self.client.post("/api/models/second/actions", json={"action": "enable"})
            self.assertEqual(invalid.status_code, 422)
            manage.assert_not_called()
            for code, status in ((3, 404), (4, 409), (1, 500)):
                manage.return_value = CompletedProcess([], code, "", "Error de prueba")
                response = await self.client.get("/api/models/second/status")
                self.assertEqual(response.status_code, status)


class ModelHelperTests(unittest.TestCase):
    def setUp(self):
        helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/vllm-save-config"))
        self.manage = helper["manage_model"]
        self.error = helper["RequestError"]
        directory = self.enter_temp_directory()
        self.catalog = directory / "models.json"
        self.start_patch(patch.dict(self.manage.__globals__, {
            "MODELS_PATH": self.catalog,
        }))
        self.catalog.write_text("{}")

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def enter_temp_directory(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def create(self, model_id, port):
        return self.manage({
            "id": model_id, "action": "create", "reserved_ports": [8000, 8080],
            "config": {**CONFIG, "port": port, "auto_start": False},
        })

    def test_concurrent_creates_preserve_catalog_and_reserve_port_once(self):
        with ThreadPoolExecutor() as executor:
            first = executor.submit(self.create, "first", 8011)
            second = executor.submit(self.create, "second", 8012)
            self.assertEqual(first.result()["port"], 8011)
            self.assertEqual(second.result()["port"], 8012)
        self.assertEqual(set(json.loads(self.catalog.read_text())), {"first", "second"})
        for port in (8000, 8080, 8011):
            with self.assertRaises(self.error) as error:
                self.create("third", port)
            self.assertEqual(error.exception.code, 4)

    def test_delete_checks_runtime_and_autostart(self):
        self.create("first", 8011)
        request = {"id": "first", "action": "delete"}
        for states in (["active"], ["inactive", True], ["inactive", False]):
            with patch.dict(self.manage.__globals__) as namespace:
                namespace["systemctl"] = Mock(side_effect=states)
                if states[-1] is False:
                    self.manage(request)
                else:
                    with self.assertRaises(self.error):
                        self.manage(request)
        self.assertEqual(json.loads(self.catalog.read_text()), {})
