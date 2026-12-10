import type { Metadata } from "next";
import Shell from "./shell";
import "./styles.css";
import "./shell.css";
import "./dashboard.css";

export const metadata: Metadata = {
  title: { default: "VeriClaim", template: "%s | VeriClaim" },
  description: "Run synthetic insurance claims and review their evidence.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
