import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WeComPhonePage } from "./WeComPhonePage";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("qrcode.react", () => ({ QRCodeSVG: ({ value }: { value: string }) => <svg role="img" data-url={value} /> }));

afterEach(() => {
    cleanup();
    window.history.replaceState(null, "", "/");
});

function openPage(params: Record<string, string>) {
    window.history.replaceState(null, "", "/wecom-phone#" + new URLSearchParams(params));
    render(<WeComPhonePage />);
}

it("encodes only the same-origin authorization endpoint and preserves the desktop return path", () => {
    const state = "a".repeat(43);
    openPage({ flow: "scan", state, return_to: "/workspace/?entry=group#history" });
    expect(screen.getByRole("img")).toHaveAttribute("data-url", location.origin + "/api/v1/user/wecom/phone/authorize?state=" + state);
    expect(screen.getByRole("link")).toHaveAttribute("href", location.origin + "/workspace/?entry=group#history");
});

it.each(["https://other.example/", "//other.example/", "/\\other.example/", "javascript:alert(1)"])(
    "discards an untrusted return destination %s", path => {
        openPage({ flow: "unavailable", return_to: path });
        expect(screen.getByRole("link")).toHaveAttribute("href", location.origin + "/");
    }
);

it("lets an in-app employee consent or skip without leaving the session", () => {
    const state = "x".repeat(43);
    openPage({ flow: "consent", state, return_to: "/workspace/" });
    expect(screen.getByText("login.wecomPhone.authorize")).toHaveAttribute("href", location.origin + "/api/v1/user/wecom/phone/authorize?state=" + state);
    expect(screen.getByText("login.wecomPhone.continue")).toHaveAttribute("href", location.origin + "/workspace/");
    expect(screen.queryByRole("img")).toBeNull();
});

it("shows an expired result instead of encoding an invalid state", () => {
    openPage({ flow: "scan", state: "https://other.example" });
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("heading")).toHaveTextContent("expired.title");
});

it.each(["done", "cancelled", "conflict", "mismatch", "expired", "unavailable"])(
    "directs the mobile reader back to the signed-in computer for %s", flow => {
        openPage({ flow, desktop: "1" });
        expect(screen.getByRole("heading")).toHaveTextContent(flow + ".title");
        expect(screen.getByText("login.wecomPhone.returnToComputer")).toBeVisible();
        expect(screen.queryByRole("link")).toBeNull();
    }
);
