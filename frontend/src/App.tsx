import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Suspense } from "react";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Toaster } from "sonner";

import { Layout } from "@/components/Layout";
import { Skeleton } from "@/components/ui/skeleton";
import { AuthProvider } from "@/lib/auth";
import { ThemeProvider, useTheme } from "@/lib/theme";
import { appRoutes, Login } from "@/routes";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

function PageFallback() {
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4" aria-busy="true">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-64" />
      <Skeleton className="h-32" />
    </div>
  );
}

const lazyPage = (Page: React.ComponentType) => (
  <Suspense fallback={<PageFallback />}>
    <Page />
  </Suspense>
);

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      ...appRoutes.map(({ path, element }) => ({ path, element: lazyPage(element) })),
      { path: "/login", element: lazyPage(Login) },
    ],
  },
]);

function ThemedToaster() {
  const { resolved } = useTheme();
  return <Toaster theme={resolved} position="top-right" richColors closeButton />;
}

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <RouterProvider router={router} />
          <ThemedToaster />
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
