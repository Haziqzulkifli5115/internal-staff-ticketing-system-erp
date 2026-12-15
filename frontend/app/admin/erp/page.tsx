"use client";

import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatTime } from "@/lib/types";

interface Field {
  name: string; label: string; kind: "url" | "text" | "secret" | "textarea" | "number" | "checkbox";
  required: boolean; placeholder: string; help: string; default: string;
}
interface Provider { code: string; label: string; status: "tested" | "built"; note: string; fields: Field[] }
interface Connection {
  provider: string; label: string; status: string; values: Record<string, string>;
  secrets_set: Record<string, boolean>; source: "env" | "database"; capabilities: string[]; as_of: string | null;
  last_test_at: string | null; last_test_ok: boolean | null; last_test_detail: string | null;
}
interface TestResult { ok: boolean; checks: { name: string; ok: boolean; detail: string; warn: boolean }[] }

const LOOKUP_LABEL: Record<string, string> = {
  stock: "Stock", purchase_orders: "Purchase orders", work_orders: "Work orders", bom: "Bills of materials",
  item_prices: "Prices", part_cost: "Part costs", sales_orders: "Customer orders",
};

const GENERIC_EXAMPLE = JSON.stringify({
  item: { path: "/items/{code}", list: "", fields: { code: "sku", name: "title", uom: "unit" } },
  stock: { path: "/stock?item={code}", list: "data", fields: { warehouse: "location", on_hand: "qty" } },
}, null, 2);

export default function ErpConnectionPage() {
  const { user } = useAuth();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [current, setCurrent] = useState<Connection | null>(null);
  const [provider, setProvider] = useState("none");
  const [values, setValues] = useState<Record<string, string>>({});
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [test, setTest] = useState<TestResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    const [list, conn] = await Promise.all([api<Provider[]>("/admin/erp/providers"), api<Connection>("/admin/erp")]);
    setProviders(list);
    setCurrent(conn);
    setProvider(conn.provider);
    setValues(conn.values);
    setSecrets({});
  }, []);

  useEffect(() => {
    if (user?.role === "admin") load().catch(setError);
  }, [user, load]);

  if (user && user.role !== "admin") {
    return <Shell title="ERP connection"><ErrorBox error={new Error("Only the system admin can open this page.")} /></Shell>;
  }

  const chosen = providers.find((p) => p.code === provider);
  const sameAsSaved = current?.provider === provider;

  function choose(code: string) {
    setProvider(code);
    setTest(null);
    setSecrets({});
    // Back to the saved settings for the saved ERP, otherwise start from that ERP's defaults
    setValues(current && code === current.provider ? current.values : {});
  }

  // Only this ERP's fields are sent; secrets left empty keep the saved ones
  const body = () => {
    const fields = chosen?.fields ?? [];
    return {
      provider,
      values: Object.fromEntries(fields.filter((f) => f.kind !== "secret").map((f) => [f.name, values[f.name] ?? ""])),
      secrets: Object.fromEntries(fields.filter((f) => f.kind === "secret" && secrets[f.name]).map((f) => [f.name, secrets[f.name]])),
    };
  };

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await fn();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const testIt = () => run(async () => setTest(await api<TestResult>("/admin/erp/test", { method: "POST", json: body() })));
  const save = () => run(async () => {
    await api<Connection>("/admin/erp", { method: "PUT", json: body() });
    await load();
    setSaved(true);
    setTest(await api<TestResult>("/admin/erp/test", { method: "POST" }));   // test what was saved
    setCurrent(await api<Connection>("/admin/erp"));
  });

  function input(f: Field) {
    const value = values[f.name] ?? "";
    const set = (v: string) => setValues({ ...values, [f.name]: v });
    if (f.kind === "secret") {
      const isSaved = sameAsSaved && current?.secrets_set[f.name];
      return (
        <input type="password" value={secrets[f.name] ?? ""} maxLength={2000} autoComplete="new-password"
               onChange={(e) => setSecrets({ ...secrets, [f.name]: e.target.value })}
               placeholder={isSaved ? "Saved (encrypted); leave empty to keep" : f.placeholder} />
      );
    }
    if (f.kind === "checkbox") {
      return <input type="checkbox" checked={value === "true"} onChange={(e) => set(e.target.checked ? "true" : "false")} />;
    }
    if (f.kind === "textarea") {
      return <textarea rows={12} value={value} maxLength={20000} className="mono" onChange={(e) => set(e.target.value)}
                       placeholder={provider === "generic_rest" ? GENERIC_EXAMPLE : f.placeholder} />;
    }
    return (
      <input type={f.kind === "number" ? "number" : "text"} value={value} onChange={(e) => set(e.target.value)}
             maxLength={300} placeholder={f.default || f.placeholder} autoComplete="off" />
    );
  }

  return (
    <Shell title="ERP connection">
      {!current ? <Spinner /> : (
        <>
          <div className="card">
            <h3>In use now: {current.label}</h3>
            <p className="muted small">
              {current.source === "env" ? "From the server's .env file (not chosen here yet)." : "Chosen on this page."}
              {current.as_of && <> Data as of {current.as_of}.</>}
            </p>
            {current.provider === "none" ? (
              <p>The AI answers from approved documents. Questions that need live ERP data go to the department.</p>
            ) : (
              <p>The AI can look up: {current.capabilities.map((c) => LOOKUP_LABEL[c] ?? c).join(", ") || "nothing yet"}.
                Prices and costs are still only shown to the people allowed to see them.</p>
            )}
            {current.last_test_at && (
              <p className={current.last_test_ok ? "small" : "small text-danger"}>
                Last test {formatTime(current.last_test_at)}: {current.last_test_ok ? "passed" : "failed"}
                {current.last_test_detail && <> ({current.last_test_detail})</>}
              </p>
            )}
          </div>

          <div className="card form">
            <h3>Choose your ERP</h3>
            <p className="hint">PartsDesk reads from the ERP you already use; it never changes anything in it.
              Use a login that the ERP itself limits to reading.</p>
            <ErrorBox error={error} />
            <label>ERP
              <select value={provider} onChange={(e) => choose(e.target.value)}>
                {providers.map((p) => <option key={p.code} value={p.code}>{p.label}</option>)}
              </select>
            </label>
            {chosen && (
              <p className="hint">
                {chosen.note}
                {chosen.status === "built" && <> Built from the vendor&apos;s API documentation: press Test connection
                  with your system before relying on it.</>}
              </p>
            )}

            {chosen?.fields.map((f) => (
              <label key={`${provider}-${f.name}`} className={f.kind === "checkbox" ? "check" : undefined}>
                {f.kind === "checkbox" ? <>{input(f)} {f.label}</> : <>{f.label}{!f.required && " (optional)"}{input(f)}</>}
                {f.help && <span className="hint">{f.help}</span>}
              </label>
            ))}

            <div className="actions">
              <button type="button" className="button" disabled={busy} onClick={testIt}>Test connection</button>
              <button type="button" className="button primary" disabled={busy} onClick={save}>Save and use</button>
              {busy && <Spinner />}
              {saved && <span className="small">Saved. Every part of PartsDesk uses it within 30 seconds.</span>}
            </div>
            {test && (
              <div className={test.ok ? "alert alert-ok" : "alert alert-error"}>
                <strong>{test.ok ? "Connection works" : "Connection failed"}</strong>
                <ul>{test.checks.map((c, i) => (
                  <li key={i}>{c.ok ? (c.warn ? "Check" : "OK") : "Failed"}: {c.name}{c.detail && ` (${c.detail})`}</li>
                ))}</ul>
              </div>
            )}
          </div>
        </>
      )}
    </Shell>
  );
}
