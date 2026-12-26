"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function LoginPage() {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Shown until the server says otherwise, because a sleeping demo server takes minutes to answer.
  const [guestEnabled, setGuestEnabled] = useState(true);
  useEffect(() => {
    api.guestEnabled().then((r) => setGuestEnabled(r.enabled), () => {});
  }, []);

  async function enter(getToken: () => Promise<{ access_token: string }>, guest: boolean) {
    setBusy(true);
    setError(null);
    try {
      const { access_token } = await getToken();
      window.localStorage.setItem("openeval_token", access_token);
      if (guest) window.localStorage.setItem("openeval_guest", "1");
      else window.localStorage.removeItem("openeval_guest");
      // A full page load, so nothing cached for the previous account is left.
      window.location.href = "/";
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    enter(() => (mode === "login" ? api.login(email, password) : api.register(email, password)), false);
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
        {guestEnabled && (
          <div className="mt-8">
            <button
              disabled={busy}
              onClick={() => enter(api.guest, true)}
              className="rounded-lg bg-accent px-5 py-2.5 font-medium text-ground hover:bg-accent/85 disabled:opacity-50"
            >
              {busy ? "Opening..." : "Explore the demo"}
            </button>
            <p className="mt-3 text-sm text-muted">No account needed. Sample data, read-only.</p>
          </div>
        )}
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
            className={`w-full rounded-lg disabled:opacity-50 py-2 font-medium ${
              guestEnabled ? "border border-line hover:bg-line" : "bg-accent text-ground hover:bg-accent/85"
            }`}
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
