import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

import { auth } from "@/auth";
import { AppShell } from "@/features/shell/AppShell";
import { Providers } from "./providers";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

export const metadata: Metadata = {
  title: {
    template: "%s · Grovsen",
    default: "Grovsen · AI Agronomist",
  },
  description: "Greenhouse monitoring and anomaly detection for Grovsen operators",
};

// Static literal (no user input): restores the persisted theme before first
// paint so a dark-mode reload never flashes light. Key matches ThemeToggle.
const THEME_INIT_SCRIPT = `(function () {
  try {
    var theme = localStorage.getItem("theme");
    if (theme === "dark" || theme === "light") {
      document.documentElement.dataset.theme = theme;
    }
  } catch (e) {}
})();`;

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Seeds useScope()'s tenant default (see SessionTenantContext) — proxy.ts
  // already fail-closes anonymous requests before they reach a page, so a
  // null session here only happens on public routes like /login.
  const session = await auth();
  const tenantId = session?.user?.tenantId ?? null;
  // Recorded as operator_id on committing actions (Sensors & coverage).
  const operatorEmail = session?.user?.email ?? null;

  return (
    <html lang="en" className={`${inter.variable} h-full antialiased`}>
      <body className="min-h-full">
        {/* biome-ignore lint/security/noDangerouslySetInnerHtml: static theme-restore literal */}
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
        <Providers tenantId={tenantId} operatorEmail={operatorEmail}>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
