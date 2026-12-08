export function getBiamLoginError(search: string): string | null {
    const code = new URLSearchParams(search).get('biam_error');
    return code && ['config', 'state', 'upstream', 'account', 'access'].includes(code) ? code : null;
}

export function isBiamLoginLanding(): boolean {
    return location.pathname === `${__APP_ENV__.BASE_URL}/`
        && new URLSearchParams(location.search).get('biam_login') === '1';
}
