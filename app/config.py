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
    {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
    {"id": "deepseek-chat", "name": "DeepSeek Chat"},
]
DEFAULT_MODEL = "deepseek-v4-pro"

# --- Context Window ---
MAX_CONTEXT_TOKENS = 60000

# --- System Prompt ---
SYSTEM_PROMPT = "You are a helpful assistant."
