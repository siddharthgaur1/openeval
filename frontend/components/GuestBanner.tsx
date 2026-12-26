"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

export function GuestBanner() {
  const pathname = usePathname();
  const [guest, setGuest] = useState(false);
  useEffect(() => setGuest(window.localStorage.getItem("openeval_guest") === "1"), []);

  if (!guest || pathname === "/login") return null;
  return (
    <div role="status" className="border-b border-line bg-raised px-6 py-2 text-sm text-muted">
      You&apos;re viewing a read-only demo. The traces are generated; the two eval runs are real.{" "}
      <Link href="/login" className="text-accent underline">
        Log in or register
      </Link>{" "}
      to use your own data.
    </div>
  );
}
