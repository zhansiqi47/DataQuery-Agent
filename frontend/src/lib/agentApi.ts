/**
 * 智能体接口客户端
 * 封装后端 /api/query SSE 流式接口请求与事件解析逻辑
 */
import type { AgentEvent, ChatSession, CurrentUser, StoredMessage } from "../types/agent";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "";

type QueryOptions = {
  signal?: AbortSignal;
  onEvent: (event: AgentEvent) => void;
};

export class ApiError extends Error {
  constructor(public readonly status: number) {
    super(`接口请求失败：HTTP ${status}`);
  }
}

async function requestJson<T>(request: Promise<Response>): Promise<T> {
  const response = await request;
  if (!response.ok) {
    throw new ApiError(response.status);
  }
  return (await response.json()) as T;
}

export function login(username: string, password: string) {
  return requestJson<{ access_token: string }>(fetch(`${API_BASE_URL}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
    redirect: "error",
  }));
}

export function createAgentApi(token: string, onUnauthorized: () => void) {
  async function authenticatedFetch(path: string, options?: RequestInit) {
    const headers = new Headers(options?.headers);
    headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      redirect: "error",
    });
    if (response.status === 401) onUnauthorized();
    return response;
  }

  return {
    currentUser: (signal?: AbortSignal) =>
      requestJson<CurrentUser>(authenticatedFetch("/api/auth/me", { signal })),
    listSessions: (signal?: AbortSignal) =>
      requestJson<{ sessions: ChatSession[] }>(authenticatedFetch("/api/sessions", { signal })),
    createSession: () =>
      requestJson<{ session_id: string }>(authenticatedFetch("/api/sessions", { method: "POST" })),
    getSessionMessages: (sessionId: string, signal?: AbortSignal) =>
      requestJson<{ messages: StoredMessage[] }>(authenticatedFetch(
        `/api/sessions/${encodeURIComponent(sessionId)}/messages`, { signal },
      )),
    streamQuery: (sessionId: string, query: string, { signal, onEvent }: QueryOptions) =>
      readAgentEvents(authenticatedFetch("/api/query", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
        },
        body: JSON.stringify({ session_id: sessionId, query }),
        signal,
      }), onEvent),
  };
}

async function readAgentEvents(request: Promise<Response>, onEvent: QueryOptions["onEvent"]) {
  const response = await request;
  if (!response.ok) {
    throw new ApiError(response.status);
  }

  if (!response.body) {
    throw new Error("浏览器未返回可读取的流式响应。");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split(/\n\n/);
    buffer = chunks.pop() ?? "";

    for (const chunk of chunks) {
      const event = parseSseChunk(chunk);
      if (event) {
        onEvent(event);
      }
    }
  }

  buffer += decoder.decode();
  const tail = parseSseChunk(buffer);
  if (tail) {
    onEvent(tail);
  }
}

function parseSseChunk(chunk: string): AgentEvent | null {
  const payload = chunk
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.replace(/^data:\s?/, ""))
    .join("\n")
    .trim();

  if (!payload) return null;

  try {
    return JSON.parse(payload) as AgentEvent;
  } catch {
    return {
      type: "error",
      message: `无法解析后端事件：${payload}`,
    };
  }
}
