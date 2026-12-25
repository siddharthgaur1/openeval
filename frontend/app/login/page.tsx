"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { access_token } = mode === "login" ? await api.login(email, password) : await api.register(email, password);
      window.localStorage.setItem("openeval_token", access_token);
      router.push("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto grid max-w-4xl items-center gap-14 py-10 md:min-h-[75vh] md:grid-cols-2">
      <div>
        <p className="font-display text-xl font-medium">OpenEval</p>
        <p className="mt-6 font-display text-4xl font-medium leading-tight">
          Know when a prompt change <span className="text-accent">makes things worse</span>
        </p>
        <p className="mt-5 text-muted">
          Trace every LLM call, score it with 24 built-in evaluators, and fail the pull request when quality drops.
        </p>
      </div>
      <div className="space-y-6 rounded-xl border border-line bg-raised p-7">
        <h1 className="font-display text-2xl">{mode === "login" ? "Log in" : "Create an account"}</h1>
        <form onSubmit={submit} className="space-y-4">
          <input
            type="email"
            placeholder="Email"
            aria-label="Email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-full rounded-lg border border-line bg-ground px-3 py-2.5"
          />
          <input
            type="password"
            placeholder="Password"
            aria-label="Password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full rounded-lg border border-line bg-ground px-3 py-2.5"
          />
          {error && <p className="text-red-400 text-sm">{error}</p>}
          <button
            disabled={busy}
            type="submit"
            className="w-full rounded-lg bg-accent text-ground hover:bg-accent/85 disabled:opacity-50 py-2 font-medium"
          >
            {busy ? "Please wait..." : mode === "login" ? "Log in" : "Register"}
          </button>
        </form>
        <button className="text-sm text-muted underline" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "Need an account? Register" : "Already have an account? Log in"}
        </button>
      </div>
    </div>
  );
}
