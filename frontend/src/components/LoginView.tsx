import { BarChart3 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ApiError, login } from "../lib/agentApi";

export function LoginView({ notice, onLogin }: {
  notice: string | null;
  onLogin: (token: string) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) return;
    setIsSubmitting(true);
    setError(null);
    try {
      const { access_token } = await login(username.trim(), password);
      onLogin(access_token);
    } catch (err) {
      setError(err instanceof ApiError && [401, 422].includes(err.status)
        ? "用户名或密码不正确。"
        : "暂时无法登录，请检查后端连接后重试。");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center bg-parchment px-4 py-8 text-ink">
      <form onSubmit={submit} className="w-full max-w-sm space-y-5 border border-ink/10 bg-[#fffaf1] p-6 shadow-line sm:p-8">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center bg-ink text-parchment">
            <BarChart3 className="h-5 w-5" aria-hidden="true" />
          </div>
          <h1 className="text-xl font-semibold">登录电商问数</h1>
        </div>
        {(error || notice) && <p role="alert" className="text-sm text-tomato">{error || notice}</p>}
        <label className="block text-sm font-medium">
          用户名
          <input
            name="username"
            type="text"
            autoComplete="username"
            autoCapitalize="none"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            className="mt-2 h-11 w-full border border-ink/15 bg-white/75 px-3 font-normal outline-none focus:border-moss"
          />
        </label>
        <label className="block text-sm font-medium">
          密码
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className="mt-2 h-11 w-full border border-ink/15 bg-white/75 px-3 font-normal outline-none focus:border-moss"
          />
        </label>
        <button type="submit" disabled={isSubmitting} className="h-11 w-full bg-ink text-sm font-semibold text-parchment hover:bg-soot disabled:bg-ink/35">
          {isSubmitting ? "登录中…" : "登录"}
        </button>
      </form>
    </main>
  );
}
