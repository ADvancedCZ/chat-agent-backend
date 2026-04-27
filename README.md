# Chat Agent Backend

A FastAPI-based backend that provides a session-aware LLM chat interface, supporting both non-streaming and Server-Sent Events (SSE) streaming connections.

## Features
- **Session Management**: Automatically stores chat history to provide ongoing context across multiple messages.
- **Context Window Management**: Automatically trims oldest messages when the token limit is reached.
- **Intelligent Session Naming**: Uses the LLM to automatically generate and update session names based on the conversation topic.
- **Streaming Support**: Streams LLM responses chunk-by-chunk via SSE.
- **Model Selection**: Supports switching between configured LLM models (e.g., DeepSeek models).

## Prerequisites
- Python 3.10+
- A funded DeepSeek API key

## Setup & Running

1. **Install dependencies:**
   Make sure you are in a virtual environment, then run:
   ```bash
   pip install -r requirements.txt
   # OR if no requirements.txt exists:
   # pip install fastapi uvicorn pydantic anthropic python-dotenv
   ```

2. **Configure environment:**
   Create a `.env` file in the root directory (same level as `main.py`) with:
   ```env
   DEEPSEEK_API_KEY=your-api-key-here
   # Optional:
   # DEEPSEEK_API_BASE_URL=https://api.deepseek.com/beta
   ```

3. **Start the server:**
   ```bash
   uvicorn main:app --reload
   ```
   The backend will start on `http://localhost:8000`.

## API Endpoints
- `GET /sessions`: List all chat sessions.
- `GET /sessions/{session_id}`: Retrieve full history for a session.
- `GET /models`: Retrieve available models.
- `POST /chat`: Send a message and get a full response.
- `POST /chat/stream`: Send a message and get a streaming response via SSE.
