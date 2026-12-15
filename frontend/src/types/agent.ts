/**
 * 智能体类型定义
 * 定义问数智能体前端使用的 SSE 事件、流程步骤和聊天消息类型
 */
export type ProgressStatus = "running" | "success" | "error";

export type ProgressEvent = {
  type: "progress";
  step: string;
  status: ProgressStatus;
};

export type ResultEvent = {
  type: "result";
  data: unknown;
  turn_id?: string;
} & ResultPresentation;

export type ErrorEvent = {
  type: "error";
  message: string;
};

export type AgentEvent = ProgressEvent | ResultEvent | ErrorEvent;

export type StepState = {
  step: string;
  status: ProgressStatus;
  updatedAt: number;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: number;
  // 历史数据的 MySQL DATETIME 不含时区，原样标注避免误当成浏览器本地时间。
  timeLabel?: string;
  status?: "streaming" | "done" | "error";
  steps?: StepState[];
  result?: unknown;
  error?: string;
  turnId?: string;
  explanation?: ResultExplanation;
  chart?: ChartSpec | null;
  executedSql?: string;
};

export type ChatSession = {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
};

export type StoredMessage = {
  id: string;
  turn_id: string;
  role: "user" | "assistant";
  content: string | null;
  status: string;
  created_at: string;
  presentation?: ResultPresentation | null;
};

export type CurrentUser = {
  id: string;
  username: string;
};

export type ChartKind = "line" | "bar";

export type ChartSpec = {
  kinds: ChartKind[];
  x_axis: string;
  y_axis: string;
  labels: string[];
  values: number[];
};

export type ResultExplanation = {
  summary: string;
  metrics: { name: string; description: string }[];
};

export type ResultPresentation = {
  explanation?: ResultExplanation;
  chart?: ChartSpec | null;
  trace?: { executed_sql: string };
};
