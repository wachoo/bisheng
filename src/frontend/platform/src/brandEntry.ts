import { isBiamLoginLanding } from "./utils/biamLogin";

// A server-issued session cookie now identifies the user. Discard an older
// embedded login's bearer before the app sends its first authenticated request.
if (isBiamLoginLanding()) {
    localStorage.removeItem('ws_token');
    localStorage.removeItem('UUR_INFO');
}

const brandReady = window.__BRAND_CONFIG_READY__ || Promise.resolve();

brandReady.then(
    () => import("./index"),
    () => import("./index")
);
