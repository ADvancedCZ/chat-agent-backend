# =============================================================================
# app/config.py — Application Configuration
# =============================================================================
# Java analogy: Think of this as a Spring @ConfigurationProperties class or a
# .properties/.yaml file loaded into typed constants. Python uses the os.getenv()
# function to read environment variables (like System.getenv() in Java).
#
# python-dotenv (load_dotenv) is like Spring's dotenv support — it reads a .env
# file and exports its values into the OS environment at import time, so
# os.getenv() can find them.
# =============================================================================

import os
from dotenv import load_dotenv

# Load .env file into environment variables (like sourcing a bash script)
# This MUST run before any other app imports that read config values.
load_dotenv()

# --- API Configuration ---
# Java analogy: These are like @Value("${deepseek.api.key}") in Spring Boot.

# Required secret — raise a loud error if missing (like a missing required property)
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
if not DEEPSEEK_API_KEY:
    raise ValueError("DEEPSEEK_API_KEY not found in environment variables")

# DeepSeek exposes an Anthropic-compatible REST API at this base URL.
# The second argument to os.getenv() is the default value — like
# @Value("${key:default}") in Spring.
DEEPSEEK_API_BASE_URL = os.getenv(
    "DEEPSEEK_API_BASE_URL", "https://api.deepseek.com/anthropic"
)

# --- Model Registry ---
# Java analogy: An enum or a static List<ModelConfig>. Each dict is like a
# simple POJO with id, name, and max_tokens fields.
# max_tokens = the model's total context window size (input + output).
AVAILABLE_MODELS = [
    {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro", "max_tokens": 1_000_000},
    {"id": "deepseek-chat", "name": "DeepSeek Chat", "max_tokens": 64_000},
]
DEFAULT_MODEL = "deepseek-v4-pro"

# Java analogy: Helper method like a static utility lookup.
def get_model_limit(model_id: str) -> int:
    """Return the max_tokens (context window) for a given model ID."""
    for m in AVAILABLE_MODELS:
        if m["id"] == model_id:
            return m.get("max_tokens", 64000)
    return 64000

# --- CORS ---
# Java analogy: Spring's CorsConfiguration.addAllowedOrigin(). Allow-list of
# frontend origins that can call this API. Comma-separated in the env var,
# split into a Python list (like String.split(",") in Java).
CORS_ORIGINS = os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://localhost:3000"
).split(",")

# --- Response Limits ---
# Java analogy: @Value("${max.response.tokens:8192}"). Caps the LLM's
# output length per response to avoid runaway token consumption, even though
# the model supports much larger outputs.
MAX_RESPONSE_TOKENS = int(os.getenv("MAX_RESPONSE_TOKENS", "8192"))

# --- LLM Timeout ---
# Java analogy: RestTemplate.setReadTimeout() / OkHttpClient.callTimeout().
# Seconds to wait for a response from DeepSeek before giving up.
LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "60"))

# --- Rate Limiting ---
# Java analogy: Bucket4j / Resilience4j RateLimiter. Requests allowed per
# minute per client IP. See app/services/rate_limiter.py for implementation.
RATE_LIMIT = int(os.getenv("RATE_LIMIT", "30"))

# --- Persistence ---
# Java analogy: spring.datasource.url with a feature toggle. When enabled,
# sessions are saved to SQLite so they survive server restarts. Uses Python's
# built-in sqlite3 module (no ORM like Hibernate — just raw JDBC-style SQL).
PERSISTENCE_ENABLED = os.getenv("PERSISTENCE_ENABLED", "false").lower() == "true"
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "./data/sessions.db")

# --- System Prompt ---
# Java analogy: A default prompt template string. The LLM's "persona" or
# behavioral instructions. Can be overridden per request via ChatRequest.system.
SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT", "You are a helpful assistant.")
