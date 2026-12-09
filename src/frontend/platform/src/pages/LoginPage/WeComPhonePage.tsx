import { Button } from "@bisheng/ui";
import { QRCodeSVG } from "qrcode.react";
import { useTranslation } from "react-i18next";

const resultFlows = ["done", "cancelled", "unavailable", "conflict", "mismatch", "expired"] as const;

function isResultFlow(flow: string): flow is typeof resultFlows[number] {
    return resultFlows.some(result => result === flow);
}

function getReturnUrl(path: string | null): string {
    if (path?.startsWith("/") && !path.startsWith("//")) {
        try {
            const url = new URL(path, window.location.origin);
            if (url.origin === window.location.origin) return url.href;
        } catch {
            // An invalid callback target falls back to the platform entry.
        }
    }
    return new URL(import.meta.env.BASE_URL, window.location.origin).href;
}

export function WeComPhonePage() {
    const { t } = useTranslation("bs");
    const params = new URLSearchParams(window.location.hash.slice(1));
    const flow = params.get("flow") || "";
    const state = params.get("state") || "";
    const isPrompt = (flow === "scan" || flow === "consent") && /^[a-zA-Z0-9_-]{32,128}$/.test(state);
    const view = isPrompt ? flow : isResultFlow(flow) ? flow : "expired";
    const returnToComputer = !isPrompt && params.get("desktop") === "1";
    // Split-host deployments can pin the API origin when building the SPA.
    const apiOrigin = import.meta.env.VITE_WECOM_API_ORIGIN || window.location.origin;
    const authorizeUrl = new URL("/api/v1/user/wecom/phone/authorize", apiOrigin);
    authorizeUrl.searchParams.set("state", state);

    return (
        <main className="flex min-h-screen items-center justify-center bg-background p-4">
            <section aria-labelledby="phone-title" className="w-full max-w-md rounded-lg border bg-card p-6 text-center shadow-sm">
                <h1 id="phone-title" className="text-xl font-semibold">{t(`login.wecomPhone.${view}.title`)}</h1>
                <p className="mt-3 text-sm leading-6 text-muted-foreground">{t(`login.wecomPhone.${view}.description`)}</p>
                {view === "scan" && (
                    <QRCodeSVG className="mx-auto mt-5 max-w-full" value={authorizeUrl.href} size={196} marginSize={4}
                        role="img" title={t("login.wecomPhone.qrLabel")} />
                )}
                {view === "consent" && (
                    <div className="mt-5">
                        <Button asChild><a href={authorizeUrl.href}>{t("login.wecomPhone.authorize")}</a></Button>
                    </div>
                )}
                {returnToComputer ? (
                    <p className="mt-5 text-sm">{t("login.wecomPhone.returnToComputer")}</p>
                ) : (
                    <Button asChild className="mt-5">
                        <a href={getReturnUrl(params.get("return_to"))}>{t("login.wecomPhone.continue")}</a>
                    </Button>
                )}
            </section>
        </main>
    );
}
