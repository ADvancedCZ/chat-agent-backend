from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routes import chat, sessions, models

app = FastAPI(title="Chat Agent Backend")

# CORS — allow frontend dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(chat.router)
app.include_router(sessions.router)
app.include_router(models.router)


@app.get("/")
def health_check():
    return {"status": "ok"}