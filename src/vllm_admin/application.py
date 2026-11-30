import json
from subprocess import TimeoutExpired

from . import adapters


class OperationFailed(Exception):
    pass


def get_config():
    return adapters.read_config()


def save_config(payload):
    result = adapters.write_config(payload)
    if result.returncode == 4:
        raise ModelRequestFailed(409, result.stderr.strip())
    if result.returncode != 0:
        raise OperationFailed(result.stderr.strip())


def get_status():
    active_state = adapters.systemctl("is-active").stdout.strip()
    return status_details(active_state, adapters.health_ready)


def control_service(command):
    result = adapters.systemctl(command)
    if result.returncode != 0:
        raise OperationFailed(result.stderr)


def get_autostart():
    return adapters.systemctl("is-enabled").stdout.strip() == "enabled"


def set_autostart(enabled):
    command = "enable" if enabled else "disable"
    result = adapters.systemctl(command)
    if result.returncode != 0:
        raise OperationFailed(result.stderr.strip())


def get_metrics():
    return adapters.read_metrics()


class ModelRequestFailed(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code


def model_details(model_id, config):
    if model_id == "default":
        return {**config, "id": model_id, "port": adapters.inference_port()}
    return {**config, "id": model_id}


def list_models():
    return [
        model_details("default", get_config()),
        *(model_details(model_id, config)
          for model_id, config in sorted(adapters.read_models().items())),
    ]


def get_model(model_id):
    if model_id == "default":
        return model_details(model_id, get_config())
    catalog = adapters.read_models()
    if model_id not in catalog:
        raise ModelRequestFailed(404, "Modelo no encontrado")
    return model_details(model_id, catalog[model_id])


def model_operation(model_id, action, **fields):
    try:
        result = adapters.manage_model(model_id, action, **fields)
    except (OSError, TimeoutExpired) as error:
        raise OperationFailed("No se pudo completar la operación de systemd") from error
    if result.returncode:
        status = {2: 422, 3: 404, 4: 409}.get(result.returncode, 500)
        raise ModelRequestFailed(status, result.stderr.strip() or "Falló la operación")
    return json.loads(result.stdout)


def save_model(model_id, config, *, create=False):
    if model_id == "default":
        if config.pop("port", adapters.inference_port()) != adapters.inference_port():
            raise ModelRequestFailed(409, "El puerto principal se configura en el servicio")
        save_config(json.dumps(config))
        return get_model(model_id)

    saved = model_operation(
        model_id, "create" if create else "update", config=config,
        reserved_ports=[adapters.inference_port(), adapters.admin_port()],
    )
    return model_details(model_id, saved)


def model_action(model_id, action):
    if model_id == "default":
        if action != "status":
            control_service(action)
        return get_status()

    result = model_operation(model_id, action)
    return status_details(result["active_state"], lambda: adapters.health_ready(result["port"]))


def status_details(active_state, health_ready):
    running = active_state in {"active", "reloading"}
    ready = running and health_ready()
    state = {
        "activating": "starting",
        "deactivating": "stopping",
        "failed": "failed",
    }.get(active_state, "stopped")
    if running:
        state = "ready" if ready else "starting"
    return {"running": running, "ready": ready, "state": state}


def model_autostart(model_id, enabled=None):
    if model_id == "default":
        if enabled is not None:
            set_autostart(enabled)
        return {"enabled": get_autostart()}
    action = "get-autostart" if enabled is None else "enable" if enabled else "disable"
    return model_operation(model_id, action)
