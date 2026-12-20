import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { LoginForm } from "@/components/views/login";

export const metadata = { title: "Sign in · DevGuard AI" };

export default function LoginPage() {
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-16">
      <Suspense fallback={<Spinner />}>
        <LoginForm />
      </Suspense>
    </main>
  );
}
