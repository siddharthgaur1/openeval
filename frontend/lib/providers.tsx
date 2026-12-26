"use client";

import { MutationCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

export function Providers({ children }: { children: React.ReactNode }) {
  const [error, setError] = useState<string | null>(null);
  // Most forms don't show their own errors, so a refused change would look like a dead button.
  const [client] = useState(
    () => new QueryClient({ mutationCache: new MutationCache({ onMutate: () => setError(null), onError: (e) => setError(e.message) }) }),
  );
  return (
    <QueryClientProvider client={client}>
      {children}
      {error && (
        <div role="alert" className="fixed bottom-5 right-5 z-50 flex max-w-sm items-start gap-4 rounded-lg border border-line bg-raised p-4 text-sm">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-muted underline">
            Close
          </button>
        </div>
      )}
    </QueryClientProvider>
  );
}
