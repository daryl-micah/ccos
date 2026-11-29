import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Connect Instagram — CCOS",
  robots: { index: false },
};

// Public (see proxy.ts): the creator has no CCOS login, so this server
// component calls the API directly instead of going through the Clerk BFF.
const apiInternalUrl = process.env.API_INTERNAL_URL ?? "http://api:8000";

interface LinkInfo {
  influencer_name: string;
  authorize_url: string;
  expires_at: string;
}

async function resolve(token: string): Promise<LinkInfo | null> {
  try {
    const res = await fetch(
      `${apiInternalUrl}/api/v1/instagram/connect/${encodeURIComponent(token)}`,
      { cache: "no-store" },
    );
    return res.ok ? ((await res.json()) as LinkInfo) : null;
  } catch {
    return null;
  }
}

export default async function ConnectInstagramPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const info = await resolve(token);

  return (
    <div className="mx-auto max-w-lg px-6 py-16 text-foreground">
      <h1 className="text-2xl font-semibold">Connect your Instagram</h1>
      {info ? (
        <div className="mt-6 space-y-4 leading-relaxed">
          <p>
            You&apos;ve been invited to share verified Instagram insights for{" "}
            <strong>{info.influencer_name}</strong>. Brands see your real reach,
            views, saves and shares instead of screenshots.
          </p>
          <p className="text-sm text-muted-foreground">
            We only read account and post insights. We can&apos;t post, message
            or change anything. You can disconnect any time in Instagram
            settings under Apps and websites.
          </p>
          <p className="text-sm text-muted-foreground">
            Your account must be a <strong>Business</strong> or{" "}
            <strong>Creator</strong> account. Personal accounts can switch for
            free in Instagram: Settings, Account type and tools.
          </p>
          <a
            href={info.authorize_url}
            className="inline-flex h-10 items-center rounded-md bg-primary px-6 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            Connect with Instagram
          </a>
          <p className="text-xs text-muted-foreground">
            Link valid until{" "}
            {new Date(info.expires_at).toLocaleDateString("en-IN")}. See our{" "}
            <a className="underline" href="/privacy-policy">
              privacy policy
            </a>
            .
          </p>
        </div>
      ) : (
        <p className="mt-6 leading-relaxed">
          This link is invalid, expired or already used. Ask the team that sent
          it for a new one.
        </p>
      )}
    </div>
  );
}
