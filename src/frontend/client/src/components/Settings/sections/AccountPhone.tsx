import { Button, Input } from "@bisheng/ui";
import { useQuery } from "@tanstack/react-query";
import { type FormEvent, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { getAccountPhone, verifyAccountPhone } from "~/api/user";
import { useAuthContext, useLocalize } from "~/hooks";

const outcomes = ["updated", "mismatch", "conflict", "changed", "session", "unavailable", "expired", "cancelled"];

export function AccountPhone() {
    const localize = useLocalize();
    const { user } = useAuthContext();
    const [params, setParams] = useSearchParams();
    const [result, setResult] = useState(() => {
        const status = params.get("phone_result");
        return status && outcomes.includes(status) ? status : "";
    });
    const [editing, setEditing] = useState(false);
    const [phone, setPhone] = useState("");
    const [submitting, setSubmitting] = useState(false);
    const current = useQuery({
        queryKey: ["account-phone", user?.id],
        queryFn: getAccountPhone,
        enabled: !!user?.id,
        retry: false,
        cacheTime: 0,
    });
    useEffect(() => {
        if (!params.has("phone_result")) return;
        const next = new URLSearchParams(params);
        next.delete("phone_result");
        setParams(next, { replace: true });
    }, [params, setParams]);

    const candidate = phone.trim();
    const valid = /^\+?\d{5,15}$/.test(candidate);
    const handleSubmit = async (event: FormEvent) => {
        event.preventDefault();
        if (!valid || submitting || !current.data?.biam_enabled || candidate === current.data.phone_number) return;
        setSubmitting(true);
        try {
            const authorizeUrl = await verifyAccountPhone(candidate);
            window.location.assign(authorizeUrl);
        } catch {
            setResult("unavailable");
            setSubmitting(false);
        }
    };

    return (
        <div className="border-t border-fill-2 pt-4" id="account-phone">
            <div className="flex items-center justify-between gap-4">
                <div className="min-w-0">
                    <div className="mb-1 text-[14px] text-text-3" id="account-phone-label">
                        {localize("com_account_phone")}
                    </div>
                    {!editing && (
                        <div className="text-[14px] text-text-1">
                            {current.isError ? localize("com_account_phone_load_failed") : current.data
                                ? current.data.phone_number || localize("com_account_phone_empty")
                                : localize("com_ui_loading")}
                        </div>
                    )}
                </div>
                {!editing && (current.isError ? (
                    <Button size="medium" variant="outlined" color="default" onClick={() => current.refetch()}>
                        {localize("com_ui_retry")}
                    </Button>
                ) : (
                    <Button size="medium" variant="outlined" color="default" disabled={!current.data?.biam_enabled}
                        aria-label={localize("com_account_phone_edit")} onClick={() => {
                            setPhone(current.data?.phone_number || "");
                            setResult("");
                            setEditing(true);
                        }}>
                        {localize("com_account_info_edit")}
                    </Button>
                ))}
            </div>
            {editing && (
                <form id="account-phone-form" onSubmit={handleSubmit}>
                    <Input id="account-phone-input" type="tel" autoComplete="tel" maxLength={16} value={phone}
                        aria-labelledby="account-phone-label" aria-describedby="account-phone-help" autoFocus disabled={submitting}
                        onChange={event => setPhone(event.target.value)} />
                </form>
            )}
            <p id="account-phone-help" className="mt-1 text-xs leading-5 text-text-3">{localize("com_account_phone_help")}</p>
            {current.data?.biam_enabled === false && <p className="mt-2 text-sm text-text-2">{localize("com_account_phone_disabled")}</p>}
            {result && <p role="status" className="mt-2 text-sm text-text-1">{localize("com_account_phone_" + result)}</p>}
            {editing && (
                <div className="mt-3 flex justify-end gap-2">
                    <Button type="button" color="default" variant="outlined" disabled={submitting} onClick={() => setEditing(false)}>
                        {localize("cancel")}
                    </Button>
                    <Button type="submit" form="account-phone-form" disabled={submitting || !valid || candidate === current.data?.phone_number}>
                        {localize("com_account_phone_verify")}
                    </Button>
                </div>
            )}
        </div>
    );
}
