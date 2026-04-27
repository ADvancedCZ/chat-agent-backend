import os
from dotenv import load_dotenv

load_dotenv()

# --- API Configuration ---
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
if not DEEPSEEK_API_KEY:
    raise ValueError("DEEPSEEK_API_KEY not found in environment variables")

DEEPSEEK_API_BASE_URL = os.getenv(
    "DEEPSEEK_API_BASE_URL", "https://api.deepseek.com/anthropic"
)

# --- Model Registry ---
AVAILABLE_MODELS = [
    {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro", "max_tokens": 1000000},
    {"id": "deepseek-chat", "name": "DeepSeek Chat", "max_tokens": 64000},
]
DEFAULT_MODEL = "deepseek-v4-pro"

# --- System Prompt ---
SYSTEM_PROMPT = "You are a helpful assistant."

def get_model_limit(model_id: str) -> int:
    for m in AVAILABLE_MODELS:
        if m["id"] == model_id:
            return m.get("max_tokens", 64000)
    return 64000
