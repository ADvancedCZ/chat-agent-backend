# =============================================================================
# app/routes/models.py — Model Listing Endpoint
# =============================================================================
# Java analogy: A simple @RestController returning a static enum/registry
# of available configurations. Used by the frontend to populate a model
# selector dropdown.
#
# FastAPI converts the Pydantic ModelInfo objects to JSON automatically.
# The response_model=list[ModelInfo] tells FastAPI to validate and document
# the response shape in the auto-generated OpenAPI/Swagger docs.
# =============================================================================

from fastapi import APIRouter

from app.config import AVAILABLE_MODELS
from app.models.schemas import ModelInfo

router = APIRouter()


@router.get("/models", response_model=list[ModelInfo])
def list_models():
    """Return the list of available LLM models (id + display name).

    Java analogy: @GetMapping("/models")
        public List<ModelInfo> list() {
            return MODEL_REGISTRY.stream()
                .map(m -> new ModelInfo(m.getId(), m.getName()))
                .toList();
        }

    The list comprehension [ModelInfo(**m) for m in AVAILABLE_MODELS]:
        - **m is Python's "dictionary unpacking" operator.
          If m = {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
          then ModelInfo(**m) ≈ ModelInfo(id="deepseek-v4-pro", name="DeepSeek V4 Pro").
          It's like a builder that auto-maps dict keys to constructor params.
        - [expr for x in list] is a list comprehension ≈ Stream.map().toList().
    """
    return [ModelInfo(**m) for m in AVAILABLE_MODELS]
