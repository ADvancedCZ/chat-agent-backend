from pydantic import BaseModel


class ChatRequest(BaseModel):
    session_id: str | None = None
    text: str
    model: str | None = None


class TokenUsage(BaseModel):
    used: int
    max: int


class ChatResponse(BaseModel):
    session_id: str
    session_name: str
    response: str
    token_usage: TokenUsage


class SessionSummary(BaseModel):
    id: str
    name: str
    created_at: str


class ChatTurnSchema(BaseModel):
    request: str
    response: str
    timestamp: str
    tokens_used: int


class SessionDetail(BaseModel):
    id: str
    name: str
    model: str
    created_at: str
    history: list[ChatTurnSchema]
    token_usage: TokenUsage


class ModelInfo(BaseModel):
    id: str
    name: str
