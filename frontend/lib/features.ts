"use client";

import { useEffect, useState } from "react";
import { api } from "./api";

export function useErpConnected(): boolean | null {
  const [erp, setErp] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    api<{ erp: boolean }>("/features").then((f) => { if (live) setErp(f.erp); }).catch(() => { if (live) setErp(false); });
    return () => { live = false; };
  }, []);
  return erp;
}
