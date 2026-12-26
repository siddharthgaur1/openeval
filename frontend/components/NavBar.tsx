"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

const GROUPS = [
  {
    label: "Observe",
    links: [
      { href: "/", label: "Overview" },
      { href: "/traces", label: "Traces" },
      { href: "/analytics", label: "Analytics" },
    ],
  },
  {
    label: "Evaluate",
    links: [
      { href: "/datasets", label: "Datasets" },
      { href: "/prompts", label: "Prompts" },
      { href: "/evals", label: "Eval runs" },
      { href: "/experiments", label: "Experiments" },
      { href: "/annotations", label: "Annotations" },
    ],
  },
  { label: "Project", links: [{ href: "/settings", label: "Settings" }] },
];

export function NavBar() {
  const pathname = usePathname();
  const router = useRouter();

  if (pathname === "/login") return null;

  function logout() {
    window.localStorage.removeItem("openeval_token");
    window.localStorage.removeItem("openeval_guest");
    router.push("/login");
  }

  return (
    <nav
      aria-label="Main"
      className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line px-4 py-3 lg:sticky lg:top-0 lg:h-screen lg:w-60 lg:flex-col lg:items-stretch lg:gap-6 lg:overflow-y-auto lg:border-b-0 lg:border-r lg:px-4 lg:py-7"
    >
      <Link href="/" className="mr-3 shrink-0 font-display text-xl font-medium lg:mr-0 lg:px-3">
        OpenEval
      </Link>
      {GROUPS.map((g) => (
        <div key={g.label} className="flex shrink-0 gap-1 lg:flex-col">
          <div className="hidden px-3 pb-1 text-xs text-muted lg:block">{g.label}</div>
          {g.links.map((l) => {
            const active = l.href === "/" ? pathname === "/" : pathname?.startsWith(l.href);
            return (
              <Link
                key={l.href}
                href={l.href}
                aria-current={active ? "page" : undefined}
                className={`shrink-0 rounded-lg px-3 py-2 text-sm transition-colors ${
                  active ? "bg-line font-medium text-accent" : "text-muted hover:bg-raised hover:text-ink"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </div>
      ))}
      <button
        onClick={logout}
        className="ml-auto shrink-0 rounded-lg px-3 py-2 text-left text-sm text-muted hover:bg-raised hover:text-ink lg:ml-0 lg:mt-auto"
      >
        Log out
      </button>
    </nav>
  );
}
