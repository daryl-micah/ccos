import type { Metadata } from "next";
import { ReportView } from "./report-view";

// Public, token-gated client report. Never cached (a revoked link must 404 on
// the next load), never indexed, and no Referer so the token can't leak.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Campaign report",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function SharedReportPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  return <ReportView token={token} />;
}
