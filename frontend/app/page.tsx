import { SystemStatus } from "@/components/system-status";
import { Landing } from "@/components/views/login";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-2xl flex-1 px-6 py-16">
      <Landing />
      <h2 className="mt-12 mb-3 text-sm font-semibold uppercase tracking-wide text-zinc-500">
        System status
      </h2>
      <SystemStatus />
    </main>
  );
}
