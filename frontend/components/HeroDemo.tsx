"use client";

import { useEffect, useState } from "react";

const SAMPLES = [
  {
    q: "How many FG-BR-220 brake brackets do we have in stock?",
    a: "1,200 brake caliper mounting brackets are in stock now, and a work order for 1,500 more is planned.",
    source: "ERP: stock and work orders",
    dept: "live ERP",
    erp: true,
  },
  {
    q: "How many days of annual leave do I get after 3 years?",
    a: "16 days a year, because you are in the 2 to 5 years band. Apply at least 7 days ahead in the HR portal.",
    source: "Annual leave and medical leave policy",
    dept: "HR documents",
  },
  {
    q: "The press line stopped for 70 minutes. Who do I tell?",
    a: "The Production head and Maintenance, straight away: the stop is longer than 60 minutes. Record it in the line log too.",
    source: "Production downtime reporting SOP",
    dept: "Production documents",
  },
];

type Phase = "ask" | "think" | "type" | "done";

export default function HeroDemo({ erp }: { erp: boolean }) {
  const samples = SAMPLES.filter((s) => erp || !("erp" in s));
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>("ask");
  const [shown, setShown] = useState(0);
  const [still, setStill] = useState(false);
  const sample = samples[index % samples.length];

  useEffect(() => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    setStill(reduce);
    if (reduce) { setPhase("done"); setShown(Number.MAX_SAFE_INTEGER); }
  }, []);

  useEffect(() => {
    if (still) return;
    let timer: ReturnType<typeof setTimeout>;
    if (phase === "ask") timer = setTimeout(() => setPhase("think"), 900);
    else if (phase === "think") timer = setTimeout(() => { setShown(0); setPhase("type"); }, 1100);
    else if (phase === "type") {
      if (shown < sample.a.length) timer = setTimeout(() => setShown((n) => Math.min(sample.a.length, n + 2)), 22);
      else timer = setTimeout(() => setPhase("done"), 150);
    } else timer = setTimeout(() => { setIndex((i) => (i + 1) % samples.length); setShown(0); setPhase("ask"); }, 5200);
    return () => clearTimeout(timer);
  }, [phase, shown, sample.a.length, still, samples.length]);

  return (
    <div className="demo-window" aria-hidden="true">
      <div className="demo-bar">
        <i /><i /><i /><span>PartsDesk</span>
        <span className="demo-live"><span className="demo-live-dot" />{erp ? "Live: documents and ERP" : "Live: approved documents"}</span>
      </div>
      <div className="demo-body" key={index}>
        <div className="demo-q">{sample.q}</div>
        {phase === "think" && (
          <div className="demo-a thinking"><span className="demo-who">PartsDesk AI</span>
            <span className="dots"><i /><i /><i /></span> Checking {sample.dept}</div>
        )}
        {(phase === "type" || phase === "done") && (
          <div className="demo-a">
            <span className="demo-who">PartsDesk AI</span>
            {sample.a.slice(0, shown)}
            {phase === "type" && <span className="caret" />}
            {phase === "done" && <> <span className="balloon inline">1</span></>}
            {phase === "done" && (
              <span className="demo-source"><span className="balloon inline">1</span>{sample.source}</span>
            )}
          </div>
        )}
      </div>
      <div className="demo-steps">
        {samples.map((s, i) => <span key={s.q} className={i === index % samples.length ? "on" : undefined} />)}
      </div>
    </div>
  );
}
