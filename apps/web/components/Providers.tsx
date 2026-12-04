"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/store";

export default function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 5_000 } } }));
  const hydrate = useAuth((s) => s.hydrate);
  useEffect(() => hydrate(), [hydrate]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
