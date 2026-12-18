"use client";

import { useRef } from "react";
import { useErpConnected } from "@/lib/features";
import HeroDemo from "./HeroDemo";
import PartsScene from "./PartsScene";

const HEADLINE = ["Ask", "about", "any", "part,"];
const GRADIENT = ["policy", "or", "order."];

export default function AuthFrame({ children }: { children: React.ReactNode }) {
  const hero = useRef<HTMLElement>(null);
  const erp = useErpConnected();

  function follow(e: React.PointerEvent<HTMLElement>) {
    const box = hero.current?.getBoundingClientRect();
    if (!box) return;
    hero.current!.style.setProperty("--mx", `${e.clientX - box.left}px`);
    hero.current!.style.setProperty("--my", `${e.clientY - box.top}px`);
  }

  return (
    <div className="auth">
      <div className="aurora" aria-hidden="true"><span /><span /><span /></div>
      <section className="auth-drawing" aria-label="About PartsDesk" ref={hero} onPointerMove={follow}>
        <div className="spotlight" aria-hidden="true" />
        <PartsScene />
        <div className="auth-lede">
          <span className="pill-note"><span className="pill-tag">AI</span>Help desk for Tekmotif staff</span>
          <h1 aria-label="Ask about any part, policy or order.">
            <span aria-hidden="true">
              {HEADLINE.map((w, i) => <span key={w} className="word" style={{ "--i": i } as React.CSSProperties}>{w}</span>)}
              <br />
              {GRADIENT.map((w, i) => (
                <span key={w} className="word grad-text shine" style={{ "--i": i + HEADLINE.length } as React.CSSProperties}>{w}</span>
              ))}
            </span>
          </h1>
          <p>
            PartsDesk answers from Tekmotif&apos;s approved documents{erp ? " and live ERP data" : ""}, and shows where
            each answer came from. Anything it cannot answer goes straight to the right department.
          </p>
        </div>
        <HeroDemo key={erp ? "erp" : "docs"} erp={!!erp} />
      </section>
      <section className="auth-panel">{children}</section>
    </div>
  );
}
