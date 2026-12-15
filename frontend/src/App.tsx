/**
 * 前端应用主组件
 * 负责聊天会话状态、SSE 事件消费和整体页面布局
 */
import {
  Activity,
  BarChart3,
  Eraser,
  History,
  Leaf,
  MessageSquarePlus,
  Server,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Composer } from "./components/Composer";
import { EmptyState } from "./components/EmptyState";
import { LoginView } from "./components/LoginView";
import { MessageBubble } from "./components/MessageBubble";
import { ApiError, createAgentApi } from "./lib/agentApi";
import { cn, summarizeResult } from "./lib/format";
import type { AgentEvent, ChatMessage, ChatSession, CurrentUser, StepState, StoredMessage } from "./types/agent";

const examples = [
  "统计 2025 年第一季度各大区的 GMV，并按 GMV 从高到低排序",
  "统计 2025 年 3 月各商品品类的销量和销售额",
  "查询华东地区 2025 年第一季度销售额最高的前 5 个商品",
  "按会员等级统计 2025 年第一季度的订单数和销售额",
];

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "Vite /api proxy";
const TOKEN_STORAGE_KEY = "shopkeeper-access-token";
const SESSION_STORAGE_KEY = "shopkeeper-active-session";

function readToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function activeSessionKey(userId: string) {
  return `${SESSION_STORAGE_KEY}:${userId}`;
}

function storedTimestamp(value: string) {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? timestamp : Date.now();
}

/** 将数据库中的一问一答及结果展示信息恢复为前端消息。 */
function restoreMessages(messages: StoredMessage[]): ChatMessage[] {
  const byTurn = new Map<string, StoredMessage[]>();
  for (const message of messages) {
    const turn = byTurn.get(message.turn_id) ?? [];
    turn.push(message);
    byTurn.set(message.turn_id, turn);
  }
  const result: ChatMessage[] = [];
  for (const turn of byTurn.values()) {
    // 同一轮内先展示问题；时间戳精度不足时不能依赖随机 UUID 排序。
    const ordered = [...turn.filter((m) => m.role === "user"), ...turn.filter((m) => m.role === "assistant")];
    for (const message of ordered) {
      const createdAt = storedTimestamp(message.created_at);
      const timeLabel = message.created_at ? `${message.created_at.replace("T", " ").slice(0, 19)}（数据库时间）` : "历史记录";
      if (message.role === "user") {
        result.push({ id: message.id, role: "user", content: message.content ?? "", createdAt, timeLabel });
        if (!turn.some((m) => m.role === "assistant") && message.status !== "success") {
          result.push({
            id: `${message.id}-status`, role: "assistant", createdAt, timeLabel, status: "error",
            content: message.status === "running" ? "这次查询可能仍在运行或已中断，请稍后重新打开会话查看。" : "这次查询未成功。",
          });
        }
        continue;
      }
      const content = message.content ?? "";
      const truncated = content.endsWith("...（结果已截断）");
      const presentation = message.presentation;
      const restored: ChatMessage = {
        id: message.id,
        turnId: message.turn_id,
        role: "assistant",
        createdAt,
        timeLabel,
        status: "done",
        content: truncated ? `历史结果仅保存了部分内容：\n${content}` : content || "没有可展示的历史结果。",
        explanation: presentation?.explanation,
        chart: presentation?.chart,
        executedSql: presentation?.trace?.executed_sql,
      };
      try {
        if (!truncated) {
          const data: unknown = JSON.parse(content);
          restored.content = summarizeResult(data);
          restored.result = data;
        }
      } catch {
        // 旧记录可能只有文本，仍保留它的原始正文。
      }
      result.push(restored);
    }
  }
  return result;
}

function makeId() {
  return crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function upsertStep(steps: StepState[] = [], event: Extract<AgentEvent, { type: "progress" }>) {
  const next = steps.filter((item) => item.step !== event.step);
  next.push({
    step: event.step,
    status: event.status,
    updatedAt: Date.now(),
  });
  return next;
}

export default function App() {
  const [token, setToken] = useState(readToken);
  const tokenRef = useRef(token);
  const [loginNotice, setLoginNotice] = useState<string | null>(null);

  const updateToken = useCallback((nextToken: string | null, notice: string | null = null) => {
    tokenRef.current = nextToken;
    setToken(nextToken);
    setLoginNotice(notice);
    try {
      if (nextToken) sessionStorage.setItem(TOKEN_STORAGE_KEY, nextToken);
      else sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch { /* 禁用存储时，仍允许使用本次登录。 */ }
  }, []);

  const api = useMemo(() => token ? createAgentApi(token, () => {
    // 旧账号的请求结束时，不能清除已经重新登录的账号。
    if (tokenRef.current === token) updateToken(null, "登录已失效，请重新登录。");
  }) : null, [token, updateToken]);

  return api
    ? <ChatApp api={api} onSignOut={() => updateToken(null)} />
    : <LoginView notice={loginNotice} onLogin={updateToken} />;
}

function ChatApp({ api, onSignOut }: { api: ReturnType<typeof createAgentApi>; onSignOut: () => void }) {
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [sessionsReady, setSessionsReady] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [activeController, setActiveController] = useState<AbortController | null>(null);
  const activeRequestRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(false);
  // 同步锁防止 React 状态更新前的连点创建多份会话或发起多个请求。
  const busyRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const isStreaming = Boolean(activeController);
  const canSubmit = draft.trim().length > 0 && !isStreaming && !isLoading && sessionsReady;

  const completedCount = useMemo(
    () => messages.filter((message) => message.role === "assistant" && message.status === "done").length,
    [messages],
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeRequestRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages]);

  useEffect(() => {
    // StrictMode 会重复执行开发环境的 effect：这里只读取，不自动创建会话。
    const controller = new AbortController();
    let cancelled = false;
    async function restore() {
      try {
        const [user, { sessions: available }] = await Promise.all([
          api.currentUser(controller.signal),
          api.listSessions(controller.signal),
        ]);
        if (cancelled) return;
        setCurrentUser(user);
        setSessions(available);
        const storageKey = activeSessionKey(user.id);
        let saved: string | null = null;
        try {
          saved = localStorage.getItem(storageKey);
          const legacySession = localStorage.getItem(SESSION_STORAGE_KEY);
          if (!saved && available.some((item) => item.id === legacySession)) saved = legacySession;
        } catch { /* 浏览器可能禁用存储 */ }
        let targetId = saved ?? available[0]?.id;
        let history: { messages: StoredMessage[] } | null = null;
        if (targetId) {
          try {
            history = await api.getSessionMessages(targetId, controller.signal);
          } catch (error) {
            // 仅当已存储的 ID 无效时才切换；网络错误时保留存储，避免覆盖原会话。
            if (!(error instanceof ApiError) || ![404, 422].includes(error.status)) throw error;
            targetId = available[0]?.id;
            if (targetId) history = await api.getSessionMessages(targetId, controller.signal);
          }
          if (cancelled) return;
          if (targetId && history) {
            setSessionId(targetId);
            setMessages(restoreMessages(history.messages));
            if (!available.some((item) => item.id === targetId)) {
              setSessions([{ id: targetId, title: "当前会话", created_at: "", updated_at: "" }, ...available]);
            }
            try { localStorage.setItem(storageKey, targetId); } catch { /* 仍可在当前页面使用 */ }
          }
        }
        setSessionsReady(true);
      } catch (error) {
        if (!cancelled) {
          const detail = error instanceof Error ? `（${error.message}）` : "";
          setNotice(`无法加载会话${detail}。确认后端已启动后，点击重试连接。`);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }
    void restore();
    return () => { cancelled = true; controller.abort(); };
  }, [api, restoreAttempt]);

  const retryRestore = () => {
    setNotice(null);
    setIsLoading(true);
    setRestoreAttempt((attempt) => attempt + 1);
  };

  const rememberSession = (id: string) => {
    if (!mountedRef.current) return;
    setSessionId(id);
    try {
      if (currentUser) localStorage.setItem(activeSessionKey(currentUser.id), id);
    } catch { /* 浏览器可能禁用存储 */ }
  };

  const refreshSessions = async () => {
    const { sessions: available } = await api.listSessions();
    setSessions(available);
  };

  const makeSession = async () => {
    const { session_id: id } = await api.createSession();
    if (!mountedRef.current) return id;
    rememberSession(id);
    setMessages([]);
    setDraft("");
    // 即使刷新列表失败，也保留已经创建成功的会话。
    setSessions((current) => [{ id, title: "新会话", created_at: new Date().toISOString(), updated_at: new Date().toISOString() }, ...current]);
    try { await refreshSessions(); } catch { setNotice("会话已创建，但列表刷新失败。"); }
    return id;
  };

  const startNewSession = async () => {
    if (busyRef.current || isLoading || !sessionsReady) return;
    busyRef.current = true;
    setIsLoading(true);
    setNotice(null);
    try {
      await makeSession();
    } catch (error) {
      setNotice(error instanceof Error ? `创建会话失败：${error.message}` : "创建会话失败。");
    } finally {
      busyRef.current = false;
      setIsLoading(false);
    }
  };

  const selectSession = async (id: string) => {
    if (busyRef.current || isLoading || !sessionsReady || id === sessionId) return;
    busyRef.current = true;
    setIsLoading(true);
    setNotice(null);
    try {
      const history = await api.getSessionMessages(id);
      rememberSession(id);
      setMessages(restoreMessages(history.messages));
      setDraft("");
    } catch (error) {
      setNotice(error instanceof Error ? `读取会话失败：${error.message}` : "读取会话失败。");
    } finally {
      busyRef.current = false;
      setIsLoading(false);
    }
  };

  const startQuery = async (rawQuery = draft) => {
    const query = rawQuery.trim();
    if (!query || busyRef.current || isLoading || !sessionsReady) return;

    busyRef.current = true;
    setNotice(null);
    let targetSessionId = sessionId;
    if (!targetSessionId) {
      setIsLoading(true);
      try {
        targetSessionId = await makeSession();
      } catch (error) {
        setNotice(error instanceof Error ? `创建会话失败：${error.message}` : "创建会话失败。");
        busyRef.current = false;
        setIsLoading(false);
        return;
      }
      setIsLoading(false);
    }

    if (!mountedRef.current) return;

    const userMessage: ChatMessage = {
      id: makeId(),
      role: "user",
      content: query,
      createdAt: Date.now(),
    };

    const assistantId = makeId();
    const assistantMessage: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "正在连接问数智能体...",
      createdAt: Date.now(),
      status: "streaming",
      steps: [],
    };

    const controller = new AbortController();
    activeRequestRef.current = controller;
    setActiveController(controller);
    setDraft("");
    setMessages((current) => [...current, userMessage, assistantMessage]);

    const onEvent = (event: AgentEvent) => {
      setMessages((current) =>
        current.map((message) => {
          if (message.id !== assistantId) return message;

          if (event.type === "progress") {
            return {
              ...message,
              content: event.status === "running" ? `正在执行：${event.step}` : message.content,
              steps: upsertStep(message.steps, event),
            };
          }

          if (event.type === "result") {
            return {
              ...message,
              status: "done",
              content: summarizeResult(event.data),
              result: event.data,
              turnId: event.turn_id,
              explanation: event.explanation,
              chart: event.chart,
              executedSql: event.trace?.executed_sql,
            };
          }

          return {
            ...message,
            status: "error",
            content: "这次查询没有成功。",
            error: event.message,
          };
        }),
      );
    };

    try {
      await api.streamQuery(targetSessionId, query, { signal: controller.signal, onEvent });
      setMessages((current) =>
        current.map((message) =>
          message.id === assistantId && message.status === "streaming"
            ? { ...message, status: "error", content: "流程已结束，后端未返回查询结果。" }
            : message,
        ),
      );
    } catch (error) {
      const isAbort = error instanceof DOMException && error.name === "AbortError";
      setMessages((current) =>
        current.map((message) =>
          message.id === assistantId
            ? {
              ...message,
              status: "error",
              content: isAbort ? "已停止接收；服务端可能仍在处理，请稍后重新打开会话查看。" : "无法连接问数接口。",
              error: isAbort ? undefined : error instanceof Error ? error.message : String(error),
            }
            : message,
        ),
      );
    } finally {
      activeRequestRef.current = null;
      setActiveController(null);
      busyRef.current = false;
      if (mountedRef.current) {
        try { await refreshSessions(); } catch { setNotice("会话列表刷新失败，请稍后重试。"); }
      }
    }
  };

  const stopQuery = () => {
    activeController?.abort();
  };

  return (
    <div className="h-dvh overflow-hidden bg-parchment text-ink">
      <div className="pointer-events-none fixed inset-0 bg-[linear-gradient(90deg,rgba(32,32,29,0.045)_1px,transparent_1px),linear-gradient(rgba(32,32,29,0.035)_1px,transparent_1px)] bg-[size:48px_48px]" />
      <div className="pointer-events-none fixed inset-0 grain" />

      <div className="relative grid h-full min-h-0 overflow-hidden lg:grid-cols-[300px_minmax(0,1fr)]">
        <aside className="hidden min-h-0 border-r border-ink/10 bg-[#efe6d8]/85 backdrop-blur lg:flex lg:flex-col">
          <div className="border-b border-ink/10 px-5 py-5">
            <div className="flex items-center gap-3">
              <div className="grid h-10 w-10 place-items-center bg-ink text-parchment">
                <BarChart3 className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <div className="text-base font-semibold tracking-[0.02em]">电商问数</div>
                <div className="text-xs text-ink/50">shopkeeper-agent</div>
              </div>
            </div>
          </div>

          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4">
            <button
              type="button"
              onClick={startNewSession}
              disabled={isStreaming || isLoading || !sessionsReady}
              className="flex h-11 w-full items-center justify-center gap-2 bg-ink text-sm font-semibold text-parchment transition hover:bg-soot disabled:cursor-not-allowed disabled:bg-ink/35"
            >
              <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
              新会话
            </button>

            <section>
              <div className="mb-2 flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                <History className="h-3.5 w-3.5" aria-hidden="true" />
                历史会话
              </div>
              <div className="max-h-48 space-y-1 overflow-y-auto">
                {sessions.length === 0 && <p className="px-2 py-2 text-xs text-ink/50">暂无会话，发送问题时会自动创建。</p>}
                {sessions.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void selectSession(item.id)}
                    disabled={isStreaming || isLoading || !sessionsReady}
                    aria-current={item.id === sessionId ? "true" : undefined}
                    className={cn(
                      "w-full truncate border px-3 py-2 text-left text-sm transition disabled:cursor-not-allowed disabled:opacity-55",
                      item.id === sessionId ? "border-moss/40 bg-moss/10 font-semibold" : "border-transparent hover:bg-white/55",
                    )}
                    title={item.title || "新会话"}
                  >
                    {item.title && item.title !== "新会话" ? item.title : `新会话 · ${item.id.slice(0, 8)}`}
                  </button>
                ))}
              </div>
              <p className="mt-2 px-1 text-xs text-ink/45">列表最多显示最近 100 个会话；打开后显示最近 20 条消息。</p>
            </section>

            <section>
              <div className="mb-2 flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                <History className="h-3.5 w-3.5" aria-hidden="true" />
                样例
              </div>
              <div className="space-y-2">
                {examples.map((example) => (
                  <button
                    key={example}
                    type="button"
                    disabled={isStreaming || isLoading || !sessionsReady}
                    onClick={() => startQuery(example)}
                    className="w-full border border-ink/10 bg-white/42 px-3 py-3 text-left text-sm leading-5 text-ink/75 transition hover:border-moss/35 hover:bg-white/75 disabled:cursor-not-allowed disabled:opacity-55"
                  >
                    {example}
                  </button>
                ))}
              </div>
            </section>
          </div>

          <div className="border-t border-ink/10 p-4">
            <div className="grid gap-2 text-xs text-ink/55">
              <div className="flex items-center justify-between gap-3">
                <span className="inline-flex items-center gap-2">
                  <Server className="h-3.5 w-3.5" aria-hidden="true" />
                  API
                </span>
                <span className="truncate font-mono">{API_BASE_URL}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2">
                  <Activity className="h-3.5 w-3.5" aria-hidden="true" />
                  完成
                </span>
                <span>{completedCount}</span>
              </div>
            </div>
          </div>
        </aside>

        <main className="flex min-h-0 min-w-0 flex-col overflow-hidden">
          <header className="flex h-16 shrink-0 items-center justify-between border-b border-ink/10 bg-parchment/88 px-4 backdrop-blur lg:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <div className="grid h-9 w-9 shrink-0 place-items-center bg-moss text-white lg:hidden">
                <BarChart3 className="h-4 w-4" aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold text-ink">智能数据分析 Agent</div>
                <div className="truncate text-xs text-ink/45">FastAPI SSE / LangGraph</div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {currentUser && <span className="hidden max-w-28 truncate text-xs text-ink/55 sm:inline">{currentUser.username}</span>}
              <select
                aria-label="选择历史会话"
                value={sessionId ?? ""}
                onChange={(event) => { if (event.target.value) void selectSession(event.target.value); }}
                disabled={isStreaming || isLoading || !sessionsReady || sessions.length === 0}
                className="max-w-36 border border-ink/15 bg-white/70 px-2 py-1 text-xs text-ink lg:hidden"
              >
                {!sessionId && <option value="">选择会话</option>}
                {sessions.map((item) => <option key={item.id} value={item.id}>{item.title && item.title !== "新会话" ? item.title : `新会话 · ${item.id.slice(0, 8)}`}</option>)}
              </select>
              <button
                type="button"
                onClick={startNewSession}
                disabled={isStreaming || isLoading || !sessionsReady}
                className={cn(
                  "grid h-9 w-9 place-items-center rounded-full text-ink/55 transition hover:bg-ink/5 hover:text-ink disabled:cursor-not-allowed disabled:opacity-35",
                )}
                title="新会话"
                aria-label="新会话"
              >
                <Eraser className="h-4 w-4" aria-hidden="true" />
              </button>
            <button type="button" onClick={onSignOut} className="shrink-0 px-2 py-1 text-xs text-ink/65 hover:text-ink">
              退出登录
            </button>
            </div>
          </header>

          {notice && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-tomato/20 bg-tomato/10 px-4 py-2 text-sm text-tomato">
              <span role="alert">{notice}</span>
              {!sessionsReady && (
                <button type="button" onClick={retryRestore} className="border border-current px-3 py-1 font-semibold hover:bg-tomato/10">
                  重试连接
                </button>
              )}
            </div>
          )}

          <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
            {messages.length === 0 ? (
              <EmptyState examples={examples} onUseExample={(example) => setDraft(example)} />
            ) : (
              <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-6 lg:px-8">
                {messages.map((message) => (
                  <MessageBubble key={message.id} message={message} />
                ))}
              </div>
            )}
          </div>

          <div className="border-t border-ink/10 bg-[#efe6d8]/45 px-4 py-2 text-center text-xs text-ink/45">
            <span className="inline-flex items-center gap-2">
              <Leaf className="h-3.5 w-3.5 text-moss" aria-hidden="true" />
              {isStreaming ? "运行中" : isLoading ? "正在加载会话" : sessionsReady ? "就绪" : "会话加载失败"}
            </span>
          </div>
          <Composer
            value={draft}
            disabled={!canSubmit}
            isStreaming={isStreaming}
            onChange={setDraft}
            onSubmit={() => startQuery()}
            onStop={stopQuery}
          />
        </main>
      </div>
    </div>
  );
}
