import { describe, expect, it } from 'vitest'
import { isMobileWeChatBrowser, shouldRouteMobileWeChatToWorkspace } from './mobileWeChat'

const IPHONE_WECHAT = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.50'
const ANDROID_WECOM = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36 wxwork/4.1.10'
const DESKTOP_WECOM = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 wxwork/4.1.10'

describe('mobile WeChat browser detection', () => {
    it.each([IPHONE_WECHAT, ANDROID_WECOM])('recognizes mobile WeChat/WeCom UA %s', userAgent => {
        expect(isMobileWeChatBrowser(userAgent)).toBe(true)
    })

    it.each([
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120',
        DESKTOP_WECOM,
        'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36',
    ])('does not treat desktop or other mobile browsers as WeChat %s', userAgent => {
        expect(isMobileWeChatBrowser(userAgent)).toBe(false)
    })
})

describe('mobile WeChat workspace landing', () => {
    it('routes entry pages to the workspace, including under a base path', () => {
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT })).toBe(true)
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT, pathname: '/admin' })).toBe(true)
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT, pathname: '/custom/admin', baseUrl: '/custom' })).toBe(true)
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: ANDROID_WECOM, pathname: '/' })).toBe(true)
    })

    it('leaves deep destinations and desktop users alone', () => {
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT, pathname: '/leadboard' })).toBe(false)
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: DESKTOP_WECOM })).toBe(false)
    })

    it('keeps an explicit return target and respects workbench permissions', () => {
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT, hasPendingReturnTo: true })).toBe(false)
        expect(shouldRouteMobileWeChatToWorkspace({ userAgent: IPHONE_WECHAT, hasWorkbench: false })).toBe(false)
    })
})
