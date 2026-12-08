import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import request from "~/api/request";
import { verifyAccountPhone } from "~/api/user";
import { AccountPhone } from "./AccountPhone";

jest.mock("~/api/request", () => ({ get: jest.fn(), post: jest.fn() }));
jest.mock("~/hooks", () => ({
    useLocalize: () => (key: string) => key,
    useAuthContext: () => ({ user: { id: "example" } }),
}));
jest.mock("@bisheng/ui", () => ({
    Button: ({ size, color, variant, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { size?: string; variant?: string }) =>
        <button {...props} />,
    Input: (props: React.InputHTMLAttributes<HTMLInputElement>) => <input {...props} />,
}));

function openPage(phone: string | null, enabled = true, query = "") {
    (request.get as jest.Mock).mockResolvedValue({ data: { phone_number: phone, biam_enabled: enabled } });
    render(
        <MemoryRouter initialEntries={["/settings/account" + query]}>
            <QueryClientProvider client={new QueryClient()}><AccountPhone /></QueryClientProvider>
        </MemoryRouter>
    );
}

it("edits only a complete new number and keeps the original when verification cannot start", async () => {
    openPage("12345");
    await screen.findByText("12345");
    fireEvent.click(screen.getByRole("button", { name: "com_account_phone_edit" }));
    const input = screen.getByRole("textbox", { name: "com_account_phone" });
    const submit = screen.getByRole("button", { name: "com_account_phone_verify" });
    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: "138****1234" } });
    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: "+54321" } });
    expect(submit).toBeEnabled();
    (request.post as jest.Mock).mockRejectedValueOnce(new Error("unavailable"));
    fireEvent.click(submit);
    await screen.findByText("com_account_phone_unavailable");
    expect(request.post).toHaveBeenCalledWith("/api/v1/user/phone/verify", { phone_number: "+54321" }, { showError: false });
    fireEvent.click(screen.getByRole("button", { name: "cancel" }));
    expect(screen.getByText("12345")).toBeVisible();
});

it("explains unavailable verification while still displaying the current number", async () => {
    openPage("12345", false);
    expect(await screen.findByText("12345")).toBeVisible();
    expect(screen.getByText("com_account_phone_disabled")).toBeVisible();
    expect(screen.getByRole("button", { name: "com_account_phone_edit" })).toBeDisabled();
});

it.each(["updated", "conflict", "mismatch", "expired", "session", "cancelled", "unavailable", "changed"])(
    "shows the verification outcome %s with fresh server data", async status => {
        openPage(null, true, "?phone_result=" + status);
        await screen.findByText("com_account_phone_empty");
        expect(screen.getByRole("status")).toHaveTextContent("com_account_phone_" + status);
    }
);

it.each(["https://other.example/idp/oauth2/authorize", "https://biam.cggc.cn:1443/unrelated", "javascript:alert(1)"])(
    "rejects an unexpected verification destination %s", async target => {
        (request.post as jest.Mock).mockResolvedValueOnce({ data: { authorize_url: target } });
        await expect(verifyAccountPhone("12345")).rejects.toThrow();
    }
);
