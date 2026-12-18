"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canOpen, canReviewAccounts, homeFor, isDeptStaff, ROLE_LABEL, useAuth } from "@/lib/auth";
import {
  IconAsk, IconChart, IconShield, IconClose, IconDoc, IconInbox, IconList, IconLogout, IconMenu, IconMoon, IconPlug, IconSun,
  IconUsers, Logo,
} from "./icons";
import { useTheme } from "./theme";
import { Spinner } from "./ui";

type NavLink = { href: string; label: string; icon: React.ReactNode; show: boolean };

function initials(name: string) {
  const parts = name.replace(/[^\p{L}\s'-]/gu, " ").split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

export default function Shell({ title, actions, aside, hideTitle = false, children }: {
  title: string;
  actions?: React.ReactNode;
  aside?: React.ReactNode;
  hideTitle?: boolean;
  children: React.ReactNode;
}) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [theme, setTheme] = useTheme();
  const [navOpen, setNavOpen] = useState(false);

  const allowed = !!user && canOpen(path, user);

  useEffect(() => {
    if (loading) return;
    if (!user) router.replace(`/login?next=${encodeURIComponent(path)}`);
    else if (!canOpen(path, user)) router.replace(homeFor(user));
  }, [loading, user, router, path]);

  useEffect(() => setNavOpen(false), [path]);

  useEffect(() => {
    if (!navOpen) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setNavOpen(false); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [navOpen]);

  if (loading || !user || !allowed) return <div className="center-page"><Spinner /></div>;

  const links: NavLink[] = ([
    { href: "/tickets/new", label: "Ask a question", icon: <IconAsk />, show: user.role !== "admin" },
    { href: "/tickets", label: "My questions", icon: <IconList />, show: user.role !== "admin" },
    { href: "/queue", label: `${user.department_name} queue`, icon: <IconInbox />, show: isDeptStaff(user) },
    { href: "/overview", label: "Overview", icon: <IconChart />, show: user.role === "management" || user.role === "dept_head" },
    { href: "/documents", label: "Documents", icon: <IconDoc />, show: user.role !== "admin" },
    { href: "/account-requests", label: "Accounts", icon: <IconShield />, show: canReviewAccounts(user) },
    { href: "/admin", label: "Users and roles", icon: <IconUsers />, show: user.role === "admin" },
    { href: "/admin/erp", label: "ERP connection", icon: <IconPlug />, show: user.role === "admin" },
  ] as NavLink[]).filter((l) => l.show);

  const signOut = () => { logout(); };

  return (
    <div className={navOpen ? "app nav-open" : "app"}>
      <aside className="sidebar" id="sidebar">
        <Link href="/" className="brand">
          <span className="brand-mark"><Logo size={22} /></span>
          <span className="brand-words">
            <span className="brand-name">PartsDesk</span>
            <span className="brand-sub">Tekmotif Auto Components</span>
          </span>
        </Link>
        <nav className="nav" aria-label="Main">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="nav-link" aria-current={path === l.href ? "page" : undefined}>
              {l.icon}<span>{l.label}</span>
            </Link>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="theme-switch" role="group" aria-label="Appearance">
            <button onClick={() => setTheme("light")} aria-pressed={theme === "light"}><IconSun size={16} /> Light</button>
            <button onClick={() => setTheme("dark")} aria-pressed={theme === "dark"}><IconMoon size={16} /> Dark</button>
          </div>
          <button className="nav-link" onClick={signOut}><IconLogout /><span>Log out</span></button>
        </div>
      </aside>
      <button className="scrim" aria-label="Close menu" tabIndex={navOpen ? 0 : -1} onClick={() => setNavOpen(false)} />

      <div className={aside ? "main with-aside" : "main"}>
        <header className="title-block">
          <button className="menu-button" onClick={() => setNavOpen((o) => !o)} aria-expanded={navOpen}
                  aria-controls="sidebar" aria-label={navOpen ? "Close menu" : "Open menu"}>
            {navOpen ? <IconClose /> : <IconMenu />}
          </button>
          <div className="tb-cell tb-title">
            <span className="tb-cap">PartsDesk</span>
            {hideTitle ? <span className="tb-heading">{title}</span> : <h1 className="tb-heading">{title}</h1>}
          </div>
          <div className="tb-cell tb-person">
            <span className="avatar" aria-hidden="true">{initials(user.full_name)}</span>
            <span className="tb-person-words">
              <span className="tb-value">{user.full_name}</span>
              <span className="tb-cap">{ROLE_LABEL[user.role]}, {user.department_name}</span>
            </span>
          </div>
          {actions && <div className="tb-cell tb-actions">{actions}</div>}
        </header>

        <main className="sheet">{children}</main>
        {aside && <aside className="side-sheet">{aside}</aside>}
      </div>
    </div>
  );
}
