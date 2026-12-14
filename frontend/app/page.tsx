"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Spinner } from "@/components/ui";
import { isDeptStaff, useAuth } from "@/lib/auth";

/** Send everyone to the page they use most. */
export default function Home() {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (loading) return;
    if (!user) router.replace("/login");
    else if (user.role === "admin") router.replace("/admin");
    else if (user.role === "management") router.replace("/overview");
    else if (isDeptStaff(user)) router.replace("/queue");
    else router.replace("/tickets");
  }, [user, loading, router]);

  return <div className="center-page"><Spinner /></div>;
}
