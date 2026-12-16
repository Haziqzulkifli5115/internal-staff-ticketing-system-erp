"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { isDeptStaff, ROLE_LABEL, useAuth } from "@/lib/auth";
import {
  IconAsk, IconBuilding, IconChart, IconDoc, IconInbox, IconList, IconLogout, IconMoon, IconPlug, IconSun,
  IconUsers, Logo,
} from "./icons";
import { useTheme } from "./theme";
import { Spinner } from "./ui";

type NavLink = { href: string; label: string; icon: React.ReactNode; show: boolean };

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("");
}

/**
 * The frame of every page after login: top menu and icon rail by role, a theme switch, and a redirect
 * to /login when logged out. `aside` adds a right-hand panel (used by the ask page for recent questions);
 * `hideTitle` drops the page heading for pages that bring their own.
 */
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
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [loading, user, router, path]);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menuOpen]);

  if (loading || !user) return <div className="center-page"><Spinner /></div>;

  const links: NavLink[] = ([
    { href: "/tickets/new", label: "Ask", icon: <IconAsk />, show: user.role !== "admin" },
    { href: "/tickets", label: "My questions", icon: <IconList />, show: user.role !== "admin" },
    { href: "/queue", label: `${user.department_name} queue`, icon: <IconInbox />, show: isDeptStaff(user) },
    { href: "/overview", label: "Overview", icon: <IconChart />, show: user.role === "management" || user.role === "dept_head" },
    { href: "/documents", label: "Documents", icon: <IconDoc />, show: user.role !== "admin" },
    { href: "/admin", label: "Users and roles", icon: <IconUsers />, show: user.role === "admin" },
    { href: "/admin/erp", label: "ERP connection", icon: <IconPlug />, show: user.role === "admin" },
  ] as NavLink[]).filter((l) => l.show);

  const signOut = () => logout().then(() => router.replace("/login"));

  return (
    <div className="app">
      <header className="topbar">
        <Link href="/" className="logo-tile" aria-label="PartsDesk home"><Logo /></Link>
        <nav className="pill-nav" aria-label="Main">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className={path === l.href ? "pill active" : "pill"}>{l.label}</Link>
          ))}
        </nav>
        <div className="top-tools">
          <div className="theme-switch" role="group" aria-label="Theme">
            <button className={theme === "light" ? "on" : ""} onClick={() => setTheme("light")}
                    aria-pressed={theme === "light"} title="Light"><IconSun size={16} /></button>
            <button className={theme === "dark" ? "on" : ""} onClick={() => setTheme("dark")}
                    aria-pressed={theme === "dark"} title="Dark"><IconMoon size={16} /></button>
          </div>
          <div className="me-menu" ref={menuRef}>
            <button className="avatar" onClick={() => setMenuOpen((o) => !o)} aria-expanded={menuOpen}
                    aria-label={`${user.full_name} account menu`}>{initials(user.full_name)}</button>
            {menuOpen && (
              <div className="me-pop glass">
                <div className="me-name">{user.full_name}</div>
                <div className="me-role"><IconBuilding size={14} /> {ROLE_LABEL[user.role]} · {user.department_name}</div>
                <button className="button full" onClick={signOut}><IconLogout size={16} /> Log out</button>
              </div>
            )}
          </div>
        </div>
      </header>

      <div className={aside ? "workspace with-aside" : "workspace"}>
        <aside className="rail" aria-label="Shortcuts">
          {links.map((l) => (
            <Link key={l.href} href={l.href} title={l.label} aria-label={l.label}
                  className={path === l.href ? "rail-btn active" : "rail-btn"}>{l.icon}</Link>
          ))}
          <div className="rail-spacer" />
          <button className="rail-btn" title="Log out" aria-label="Log out" onClick={signOut}><IconLogout /></button>
        </aside>

        <main className="stage glass">
          {!hideTitle && (
            <header className="page-head">
              <h1>{title}</h1>
              <div>{actions}</div>
            </header>
          )}
          {children}
        </main>

        {aside && <aside className="side glass">{aside}</aside>}
      </div>
    </div>
  );
}
