"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { isDeptStaff, ROLE_LABEL, useAuth } from "@/lib/auth";
import { Spinner } from "./ui";

/** The frame of every page after login: navigation by role, and a redirect to /login when logged out. */
export default function Shell({ title, actions, children }: {
  title: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [loading, user, router, path]);

  if (loading || !user) return <div className="center-page"><Spinner /></div>;

  const links: { href: string; label: string; show: boolean }[] = [
    { href: "/tickets/new", label: "Ask a question", show: user.role !== "admin" },
    { href: "/tickets", label: "My questions", show: user.role !== "admin" },
    { href: "/queue", label: `${user.department_name} queue`, show: isDeptStaff(user) },
    { href: "/overview", label: "Overview", show: user.role === "management" || user.role === "dept_head" },
    { href: "/documents", label: "Documents", show: user.role !== "admin" },
    { href: "/admin", label: "Users and roles", show: user.role === "admin" },
    { href: "/admin/erp", label: "ERP connection", show: user.role === "admin" },
  ];

  return (
    <div className="layout">
      <aside className="sidebar">
        <Link href="/" className="brand">
          <span className="brand-mark">PD</span> PartsDesk
        </Link>
        <nav>
          {links.filter((l) => l.show).map((l) => (
            <Link key={l.href} href={l.href} className={path === l.href ? "nav-link active" : "nav-link"}>
              {l.label}
            </Link>
          ))}
        </nav>
        <div className="me">
          <div className="me-name">{user.full_name}</div>
          <div className="me-role">{ROLE_LABEL[user.role]} · {user.department_name}</div>
          <button className="link-button" onClick={() => logout().then(() => router.replace("/login"))}>
            Log out
          </button>
        </div>
      </aside>
      <main className="content">
        <header className="page-head">
          <h1>{title}</h1>
          <div>{actions}</div>
        </header>
        {children}
      </main>
    </div>
  );
}
