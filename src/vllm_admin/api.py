import math
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from . import application
from .application import ModelRequestFailed, OperationFailed


router = APIRouter(prefix="/api")


class VLLMConfig(BaseModel):
    model: str = Field(
        min_length=3,
        max_length=200,
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
    )

    served_model_name: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )

    gpu_memory_utilization: float = Field(gt=0, le=1)
    max_model_len: int = Field(ge=-1)
    max_num_seqs: int = Field(ge=1)
    auto_start: bool = False
    enable_auto_tool_choice: bool | None = None
    tool_call_parser: str | None = Field(
        default=None, validate_default=True, pattern=r"^[A-Za-z0-9_]{1,64}$",
    )

    memory_mode: Literal["vram", "vram_ram"] | None = None
    cpu_offload_gb: float | None = Field(
        default=None, ge=0, strict=True, allow_inf_nan=False, validate_default=True,
    )

    @field_validator("cpu_offload_gb")
    @classmethod
    def validate_cpu_offload(cls, value: float | None, info: ValidationInfo) -> float | None:
        if info.data.get("memory_mode") == "vram_ram":
            if not value:
                raise ValueError("Introduce una cantidad positiva de RAM en GiB")
        elif value:
            raise ValueError("Selecciona VRAM + RAM para usar offload")
        return value

    @field_validator("tool_call_parser")
    @classmethod
    def validate_tool_call_parser(cls, value: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("enable_auto_tool_choice") and not value:
            raise ValueError("Selecciona un analizador para activar las llamadas a herramientas")
        return value

    @field_validator("max_model_len")
    @classmethod
    def validate_max_model_len(cls, value: int) -> int:
        if value == 0:
            raise ValueError("Introduce un contexto positivo o -1 para el ajuste automático")
        return value


class AutoStartConfig(BaseModel):
    enabled: bool


async def operation_failed(_request: Request, exc: OperationFailed):
    return JSONResponse(status_code=500, content={"detail": str(exc)})


async def invalid_request(_request: Request, exc: RequestValidationError):
    errors = jsonable_encoder(exc.errors())
    for error in errors:
        value = error.get("input")
        if isinstance(value, float) and not math.isfinite(value):
            error["input"] = None
    return JSONResponse(status_code=422, content={"detail": errors})


@router.get("/config")
def get_config():
    return application.get_config()


@router.put("/config")
def update_config(config: VLLMConfig):
    application.save_config(config.model_dump_json(exclude_none=True))
    return {"message": "Configuración guardada", "restart_required": True}


@router.get("/status")
def status():
    return application.get_status()


@router.post("/start")
def start():
    application.control_service("start")
    return {"message": "vLLM iniciado"}


@router.post("/stop")
def stop():
    application.control_service("stop")
    return {"message": "vLLM detenido"}


@router.post("/restart")
def restart():
    application.control_service("restart")
    return {"message": "vLLM reiniciado"}


@router.get("/metrics")
def metrics():
    return application.get_metrics()


@router.get("/autostart")
def get_autostart():
    return {"enabled": application.get_autostart()}


@router.put("/autostart")
def set_autostart(config: AutoStartConfig):
    application.set_autostart(config.enabled)
    return {"enabled": config.enabled, "message": "Inicio automático actualizado"}


class RegisteredModelConfig(VLLMConfig):
    port: int = Field(ge=1024, le=65535)


class ModelUpdateConfig(VLLMConfig):
    port: int | None = Field(default=None, ge=1024, le=65535)


ModelID = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


class ModelRegistration(RegisteredModelConfig):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")


class ModelAction(BaseModel):
    action: Literal["start", "stop", "restart", "status"]


async def model_request_failed(_request: Request, exc: ModelRequestFailed):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@router.get("/models")
def list_models():
    return application.list_models()


@router.post("/models", status_code=201)
def create_model(config: ModelRegistration):
    if config.id == "default":
        raise ModelRequestFailed(409, "El identificador default está reservado")
    return application.save_model(
        config.id, config.model_dump(exclude={"id"}, exclude_none=True), create=True,
    )


@router.get("/models/{model_id}")
def get_model(model_id: ModelID):
    return application.get_model(model_id)


@router.put("/models/{model_id}")
def update_model(model_id: ModelID, config: ModelUpdateConfig):
    if model_id != "default" and config.port is None:
        raise ModelRequestFailed(422, "Introduce el puerto de inferencia")
    return application.save_model(model_id, config.model_dump(exclude_none=True))


@router.delete("/models/{model_id}", status_code=204)
def delete_model(model_id: ModelID):
    if model_id == "default":
        raise ModelRequestFailed(409, "El modelo principal no se puede eliminar")
    application.model_operation(model_id, "delete")
    return Response(status_code=204)


@router.post("/models/{model_id}/actions")
def model_action(model_id: ModelID, command: ModelAction):
    return application.model_action(model_id, command.action)


@router.get("/models/{model_id}/status")
def model_status(model_id: ModelID):
    return application.model_action(model_id, "status")


@router.get("/models/{model_id}/autostart")
def get_model_autostart(model_id: ModelID):
    return application.model_autostart(model_id)


@router.put("/models/{model_id}/autostart")
def set_model_autostart(model_id: ModelID, config: AutoStartConfig):
    return application.model_autostart(model_id, config.enabled)
