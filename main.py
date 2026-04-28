# =============================================================================
# main.py — Application Entry Point
# =============================================================================
# Java analogy: This is the Spring Boot @SpringBootApplication class with
# main(). FastAPI plays the role of Spring MVC / Spring Web — it handles HTTP
# routing, middleware, and lifecycle. Uvicorn is the embedded servlet container
# (like Tomcat) that actually serves the app. Start with:
#   uvicorn main:app --reload
# =============================================================================

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import config
from app.routes import chat, sessions, models

# Configure Python's logging framework (like Logback / SLF4J).
# basicConfig() is a one-shot setup — INFO level = info, warning, error.
# The format string includes timestamp, severity, logger name, and message.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Create the FastAPI application instance.
# Java analogy: new SpringApplication(MyApp.class). The title shows in
# the auto-generated OpenAPI/Swagger docs at /docs.
app = FastAPI(title="Chat Agent Backend")

# --- CORS Middleware ---
# Java analogy: A Spring Filter or WebMvcConfigurer.addCorsMappings().
# This intercepts every incoming HTTP request, checks its Origin header
# against the configured allow-list, and adds the appropriate
# Access-Control-Allow-* response headers for cross-origin requests.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,       # allowed frontend URLs
    allow_credentials=True,                  # allow cookies/auth headers
    allow_methods=["*"],                     # allow all HTTP methods
    allow_headers=["*"],                     # allow all request headers
)

# Register route modules (like Spring @Import or component-scan).
# Each router is a self-contained group of related endpoints.
# Java analogy: @RestController classes registered with Spring MVC.
app.include_router(chat.router)       # POST /chat, POST /chat/stream
app.include_router(sessions.router)   # GET /sessions, GET/POST/DELETE /sessions/{id}
app.include_router(models.router)     # GET /models

# --- Health Check Endpoints ---
# Java analogy: Spring Boot Actuator's /actuator/health endpoints.
# These are defined directly on the app (not in a router module) because
# they're tiny and don't warrant a separate file.

@app.get("/")
def health_check():
    """Basic liveness probe — confirms the web server is running."""
    return {"status": "ok"}  # FastAPI auto-serializes dict to JSON


@app.get("/health/deepseek")
def deepseek_health():
    """Readiness probe — confirms we can reach the DeepSeek API.
    Java analogy: A health indicator that checks an external dependency."""
    # Lazy import avoids circular dependency issues (common Python pattern).
    # Java analogy: ApplicationContext.getBean() called on demand.
    from app.services import llm_client

    try:
        ok = llm_client.check_api_health()
        return {"status": "ok" if ok else "error"}
    except Exception as e:
        # Return error status rather than raising — health endpoints should
        # never 500; they should report the dependency status.
        return {"status": "error", "detail": str(e)}
