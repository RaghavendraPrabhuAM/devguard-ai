"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, Suspense, useEffect } from "react";
import { useApi, useToken } from "@/lib/hooks";
import { api, tokenStore } from "@/services/api";
import { cx, Spinner } from "./ui";

const NAV = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/repositories", label: "Repositories" },
  { href: "/reviews", label: "Reviews" },
  { href: "/guidelines", label: "Guidelines" },
  { href: "/settings", label: "Settings" },
];

function NavLinks() {
  const pathname = usePathname();
  return (
    <nav className="flex gap-1 overflow-x-auto">
      {NAV.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={cx(
            "rounded-md px-3 py-1.5 text-sm font-medium whitespace-nowrap",
            pathname.startsWith(item.href)
              ? "bg-zinc-900 text-white"
              : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900",
          )}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

function UserMenu() {
  const me = useApi(() => api.me());
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="hidden text-zinc-600 sm:inline">
        {me.data ? (me.data.github_login ?? me.data.email) : ""}
      </span>
      <button
        onClick={() => tokenStore.set(null)}
        className="rounded-md px-2 py-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
      >
        Sign out
      </button>
    </div>
  );
}

/** Signed-in layout: redirects to /login without a token, shows the top navigation. */
export function AppShell({ children }: { children: ReactNode }) {
  const token = useToken();
  const router = useRouter();

  useEffect(() => {
    if (token === null) router.replace("/login");
  }, [token, router]);

  // {children} is always rendered (Next.js validates every segment for instant navigation);
  // signed-out visitors only see a spinner while they are redirected to /login.
  return (
    <div className="flex min-h-full flex-1 flex-col">
      <header className="sticky top-0 z-10 border-b border-zinc-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-3">
          <Link href="/dashboard" className="flex items-center gap-2 font-semibold text-zinc-900">
            <span className="grid h-7 w-7 place-items-center rounded-md bg-zinc-900 text-xs text-white">
              DG
            </span>
            <span className="hidden sm:inline">DevGuard AI</span>
          </Link>
          <Suspense fallback={<nav />}>
            <NavLinks />
          </Suspense>
          {token && <UserMenu />}
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">
        {token === null && <Spinner label="Redirecting to sign in" />}
        <div className={token === null ? "hidden" : undefined}>{children}</div>
      </main>
    </div>
  );
}
