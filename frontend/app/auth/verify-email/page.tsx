"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import AuthFrame from "@/components/AuthFrame";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const [state, setState] = useState<"working" | "done" | "error">("working");
  const [error, setError] = useState<unknown>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api("/auth/verify-email", { method: "POST", json: { token } })
      .then(() => setState("done"))
      .catch((err) => { setError(err); setState("error"); });
  }, [token]);

  if (state === "working") return <Spinner label="Confirming your e-mail" />;
  return (
    <div className="card auth-card">
      {state === "done" ? (
        <><h2>E-mail confirmed</h2><p>IT now reviews your account. You will get an e-mail as soon as it is approved, and then you can log in.</p></>
      ) : (
        <><h2>That did not work</h2><ErrorBox error={error} /></>
      )}
      <Link href="/login">Go to log in</Link>
    </div>
  );
}

export default function VerifyEmailPage() {
  return <AuthFrame><Suspense fallback={<Spinner />}><Verify /></Suspense></AuthFrame>;
}
