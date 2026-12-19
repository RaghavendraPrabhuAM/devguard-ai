import { SystemStatus } from "@/components/system-status";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-2xl flex-1 px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">DevGuard AI</h1>
      <p className="mt-2 text-zinc-600">
        Multi-agent code review and application security platform.
      </p>
      <h2 className="mt-10 mb-3 text-sm font-semibold uppercase tracking-wide text-zinc-500">
        System status
      </h2>
      <SystemStatus />
      <p className="mt-8 text-xs text-zinc-400">
        Phase 1 scaffold. The full dashboard arrives in Phase 8.
      </p>
    </main>
  );
}
