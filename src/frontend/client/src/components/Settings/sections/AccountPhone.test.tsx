import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { normalizeApiError } from "@bisheng/api-client";
import { fireEvent, render, screen } from "@testing-library/react";
import request from "~/api/request";
import { AccountPhone } from "./AccountPhone";

jest.mock("~/api/request", () => ({ get: jest.fn(), put: jest.fn() }));
jest.mock("~/hooks", () => ({
    useLocalize: () => (key: string) => key,
    useAuthContext: () => ({ user: { id: "example" } }),
}));
jest.mock("@bisheng/ui", () => ({
    Button: ({ size, color, variant, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { size?: string; color?: string; variant?: string }) => {
        void size; void color; void variant;
        return <button {...props} />;
    },
    Input: (props: React.InputHTMLAttributes<HTMLInputElement>) => <input {...props} />,
}));

function openPage(phone: string | null) {
    (request.get as jest.Mock).mockResolvedValue({ data: { phone_number: phone } });
    render(
        <QueryClientProvider client={new QueryClient()}><AccountPhone /></QueryClientProvider>
    );
}

it.each([null, "12345"])("saves a number from an account with %s, including an unchanged number", async previous => {
    openPage(previous);
    await screen.findByText(previous || "com_account_phone_empty");
    fireEvent.click(screen.getByRole("button", { name: "com_account_phone_edit" }));
    const input = screen.getByRole("textbox", { name: "com_account_phone" });
    const submit = screen.getByRole("button", { name: "com_ui_save" });
    fireEvent.change(input, { target: { value: "138****1234" } });
    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: "12345" } });
    expect(submit).toBeEnabled();
    (request.put as jest.Mock).mockResolvedValueOnce({ data: { phone_number: "12345" } });
    fireEvent.click(submit);
    await screen.findByText("com_account_phone_updated");
    expect(request.get).toHaveBeenCalledWith("/api/v1/user/phone", { showError: false, skip403Redirect: true });
    expect(request.put).toHaveBeenCalledWith("/api/v1/user/phone", { phone_number: "12345" }, { showError: false, skip403Redirect: true });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("12345")).toBeVisible();
});

it.each([
    [403, "com_account_phone_save_failed"],
    [409, "com_account_phone_conflict"],
    [503, "com_account_phone_save_failed"],
] as const)(
    "keeps the original number after an HTTP %s", async (status, message) => {
        openPage("+12025550142");
        await screen.findByText("+12025550142");
        fireEvent.click(screen.getByRole("button", { name: "com_account_phone_edit" }));
        fireEvent.change(screen.getByRole("textbox"), { target: { value: "+12025550143" } });
        const error = normalizeApiError({}, { message, response: { status, data: {} } });
        (request.put as jest.Mock).mockRejectedValueOnce(error);
        fireEvent.click(screen.getByRole("button", { name: "com_ui_save" }));
        expect(await screen.findByText(message)).toBeVisible();
        expect(screen.getByRole("textbox")).toHaveValue("+12025550143");
        fireEvent.click(screen.getByRole("button", { name: "cancel" }));
        expect(screen.getByText("+12025550142")).toBeVisible();
    }
);
