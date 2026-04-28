# Chat Agent Backend — Project Structure

> A guide for Java developers to understand this Python/FastAPI project layout.

---

## Top-Level View

```
chat-agent-backend/
├── main.py                  ← Entry point (like SpringBootApplication.main())
├── app/                     ← Main source package (like src/main/java/com/example/)
│   ├── config.py            ← Configuration (like application.properties + @Configuration)
│   ├── models/              ← Data classes (like POJOs / DTOs / records)
│   ├── services/            ← Business logic (like @Service beans)
│   └── routes/              ← HTTP controllers (like @RestController)
├── docs/                    ← Design docs (not code)
├── venv/                    ← Virtual environment (like Gradle/Maven local cache)
├── .env                     ← Environment variables (like .env / application-local.properties)
└── README.md
```

---

## Directory-by-Directory Guide (with Java Analogies)

### `main.py` — Application Entry Point

| Python Concept | Java Equivalent |
|---|---|
| `FastAPI()` | `new SpringApplication.run(MyApp.class)` |
| `app.add_middleware(CORSMiddleware, ...)` | `WebMvcConfigurer.addCorsMappings()` |
| `app.include_router(chat.router)` | `@Import(ChatController.class)` or component scan |
| `@app.get("/")` | `@GetMapping("/")` on a `@RestController` |

**Purpose**: Create and configure the web server, register middleware (CORS filter), mount route modules, define health-check endpoints.

---

### `app/config.py` — Application Configuration

| Python Concept | Java Equivalent |
|---|---|
| `os.getenv("KEY", "default")` | `@Value("${key:default}")` |
| `load_dotenv()` | Spring Boot's built-in `.env` support |
| Module-level constants | `@ConfigurationProperties` class fields |
| `AVAILABLE_MODELS = [...]` | Static `List<ModelConfig>` constant |

**Purpose**: All environment variables, model registry, limits, and feature toggles. Everything that would be in `application.properties` or `@ConfigurationProperties` in Spring.

---

### `app/models/` — Data Models (POJOs / DTOs)

```
app/models/
├── domain.py    ← Internal domain objects (@Entity / POJO)
└── schemas.py   ← API request/response DTOs (@RequestBody / @ResponseBody)
```

| Python Concept | Java Equivalent |
|---|---|
| `@dataclass` | Java 17+ `record` or Lombok `@Data` |
| `BaseModel` (Pydantic) | Jakarta Bean Validation DTO (`@NotNull`, `@Size`) |
| `str \| None` | `Optional<String>` (nullable field) |
| `Field(..., max_length=50000)` | `@Size(max = 50000)` |

**Key distinction**: `domain.py` has internal dataclasses (`ChatTurn`, `Session`) — like your JPA entities or domain POJOs. `schemas.py` has Pydantic models (`ChatRequest`, `ChatResponse`) — like your `@RequestBody`/`@ResponseBody` DTOs that define the API contract.

---

### `app/services/` — Business Logic Layer

```
app/services/
├── llm_client.py        ← External API client (like a FeignClient / RestTemplate wrapper)
├── session_manager.py   ← Session state management (like a @Service with a ConcurrentHashMap)
├── persistence.py       ← Database persistence (like a JDBC Repository / DAO)
└── rate_limiter.py      ← Rate limiting (like a Bucket4j / Resilience4j filter)
```

| Python Concept | Java Equivalent |
|---|---|
| Module-level singleton `_client = Anthropic(...)` | `@Service` singleton bean, created once |
| `SessionManager` class | `@Service` class — singleton injected everywhere |
| `sqlite3.connect()` | `DriverManager.getConnection()` (raw JDBC) |
| `self.sessions: dict[str, Session]` | `ConcurrentHashMap<String, Session>` |
| `__call__(self, request)` | Implementing `Function<Request, Void>` — callable object |

**Key architectural note**: Python modules are singletons by nature. The first time `from app.services.session_manager import session_manager` executes, the `SessionManager()` is created and cached. Every subsequent import gets the same instance — just like Spring's default singleton scope.

#### `llm_client.py` — DeepSeek API Integration

Wraps the Anthropic Python SDK pointed at DeepSeek's Anthropic-compatible endpoint. Like a `@FeignClient` interface:
- `chat()` → synchronous `postForObject()`
- `chat_stream()` → `ResponseEntity<StreamingResponseBody>` / SSE
- `summarize_history()` → auxiliary API call (like calling a different microservice)
- `_retry()` → `@Retryable` with exponential backoff

#### `session_manager.py` — Conversation State

The most important service. Manages all active chat sessions in an in-memory dict (like a `HashMap<String, Session>`). Also handles **context window trimming** — when conversation history exceeds the model's token limit, it compresses old turns into a summary (like a ring buffer with a compaction callback).

#### `persistence.py` — SQLite Storage

Optional write-through persistence using Python's built-in `sqlite3` module. Like a raw JDBC DAO — no ORM, just SQL strings and row mapping. Schema: `sessions` table + `chat_turns` table (1:many, FK with CASCADE).

#### `rate_limiter.py` — Request Rate Limiting

Sliding-window counter per client IP. Used as a FastAPI dependency (like a `HandlerInterceptor` that checks request count and throws `HTTPException(429)` when exceeded).

---

### `app/routes/` — HTTP Controllers

```
app/routes/
├── chat.py      ← POST /chat, POST /chat/stream (SSE)
├── sessions.py  ← GET /sessions, GET/DELETE /sessions/{id}
└── models.py    ← GET /models
```

| Python Concept | Java Equivalent |
|---|---|
| `APIRouter()` | `@RestController` class |
| `@router.post("/chat")` | `@PostMapping("/chat")` |
| `@router.get("/sessions")` | `@GetMapping("/sessions")` |
| `@router.delete("/sessions/{id}")` | `@DeleteMapping("/sessions/{id}")` |
| `BackgroundTasks` | `@Async CompletableFuture` |
| `Depends(rate_limiter)` | `HandlerInterceptor` / `WebFilter` |
| `HTTPException(404, ...)` | `throw new ResponseStatusException(NOT_FOUND, ...)` |
| `StreamingResponse(gen(), media_type="text/event-stream")` | `SseEmitter` / `Flux<ServerSentEvent>` |
| `Query(0, ge=0)` | `@RequestParam(defaultValue = "0") @Min(0)` |

**`chat.py`** is the core — handles both synchronous (`POST /chat`) and streaming (`POST /chat/stream`) LLM interactions. The streaming endpoint returns SSE events (`token`, `done`, `error`) that the frontend consumes in real time.

---

## Request Flow (like a sequence diagram)

```
Client (browser)
  │
  │  POST /chat/stream  { text, model, session_id? }
  ▼
main.py (FastAPI)
  ├── CORS middleware checks Origin header
  ├── Rate limiter checks IP request count
  ▼
routes/chat.py
  ├── Get or create Session (session_manager)
  ├── Trim history if over budget (session_manager)
  ├── Build messages array (session_manager)
  ├── Append user message
  ├── Call llm_client.chat_stream() (DeepSeek API)
  │     └── Retry on transient errors (exponential backoff)
  ├── Persist the ChatTurn (session_manager)
  │     └── Write-through to SQLite if enabled
  ├── Schedule background task (session naming via LLM)
  ▼
Client receives SSE stream:
  event: token → render token
  event: token → render token
  ...
  event: done  → update session metadata
```

---

## Key Python Concepts for Java Devs

| Python | Java | Notes |
|---|---|---|
| `dict` | `Map` / `HashMap` | `dict.get(key)` ≈ `map.get(key)` |
| `list` | `List` / `ArrayList` | `list.append(x)` ≈ `list.add(x)` |
| `@dataclass` | `record` / `@Data` | Auto-generates constructor, equals, toString |
| `f"...{var}..."` | `String.format("...%s...", var)` | Inline string interpolation |
| `str \| None` | `Optional<String>` | Union type for nullable |
| `yield` | `Iterator.next()` | Generator function, suspends/resumes |
| `with x: ...` | `try (x) { ... }` | Auto-close resource |
| `lambda: expr` | `() -> expr` | Anonymous function |
| `[x for x in list]` | `list.stream().map(...).toList()` | List comprehension |
| `module-level var` | `@Service` singleton | Python modules are singletons |
| `import x` | `import com.example.x` | Module = package |
