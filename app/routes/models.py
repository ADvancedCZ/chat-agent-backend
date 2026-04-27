from fastapi import APIRouter

from app.config import AVAILABLE_MODELS
from app.models.schemas import ModelInfo

router = APIRouter()


@router.get("/models", response_model=list[ModelInfo])
def list_models():
    """Return the list of available LLM models."""
    return [ModelInfo(**m) for m in AVAILABLE_MODELS]
