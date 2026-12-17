import PartDrawing from "./PartDrawing";

export default function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth">
      <section className="auth-drawing" aria-label="About PartsDesk">
        <PartDrawing className="animate" />
        <div className="auth-lede">
          <h1>Ask about any part, policy or order.</h1>
          <p>
            PartsDesk answers from Tekmotif&apos;s approved documents and live ERP data, and shows where each answer
            came from. Anything it cannot answer goes straight to the right department.
          </p>
        </div>
      </section>
      <section className="auth-panel">{children}</section>
    </div>
  );
}
