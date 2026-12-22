/** WeChat or WeCom in-app browser on a phone or tablet. */
export function isMobileWeChatBrowser(userAgent = typeof navigator !== 'undefined' ? navigator.userAgent : ''): boolean {
    if (!/MicroMessenger|wxwork/i.test(userAgent)) return false;
    return /Mobile|Android|iPhone|iPad|iPod|HarmonyOS/i.test(userAgent);
}

const MOBILE_WECHAT_ENTRY_PATHS = new Set(['/', '/admin', '/admin-login']);

interface MobileWorkspaceEntryOptions {
    userAgent?: string;
    hasWorkbench?: boolean | null;
    hasPendingReturnTo?: boolean;
    /** Omit to apply on any page (e.g. the login form). */
    pathname?: string;
    baseUrl?: string;
}

/** Mobile WeChat sign-in lands on the workbench unless a specific return target or no workbench access exists. */
export function shouldRouteMobileWeChatToWorkspace(options: MobileWorkspaceEntryOptions = {}): boolean {
    if (!isMobileWeChatBrowser(options.userAgent)) return false;
    if (options.hasWorkbench === false || options.hasPendingReturnTo) return false;
    if (options.pathname === undefined) return true;
    const base = (options.baseUrl ?? '').replace(/\/+$/, '');
    const path = base && options.pathname.startsWith(base) ? options.pathname.slice(base.length) : options.pathname;
    return MOBILE_WECHAT_ENTRY_PATHS.has(path.replace(/\/+$/, '') || '/');
}
