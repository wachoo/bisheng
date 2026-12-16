import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ClientDownloadPage } from '@/pages/ClientDownload/ClientDownloadPage'
import { getPublishedClientPackages, type ClientPackagePublic } from '@/controllers/API/clientPackages'

vi.mock('@/controllers/API/clientPackages', () => ({
    getPublishedClientPackages: vi.fn(),
}))

const windowsPackage: ClientPackagePublic = {
    id: 'win-1',
    platform: 'windows',
    arch: 'x64',
    version: '3.1.0',
    file_name: 'G-WORK-Desktop-3.1.0.exe',
    size: 120 * 1024 * 1024,
    sha256: 'a'.repeat(64),
    changelog: 'New features\n\nBug fixes',
    published_at: '2026-12-10T02:00:00',
    download_url: '/api/v1/client-packages/win-1/download',
}

describe('ClientDownloadPage', () => {
    beforeEach(() => {
        vi.clearAllMocks()
    })

    it('lists published installers grouped by platform', async () => {
        vi.mocked(getPublishedClientPackages).mockResolvedValue([
            windowsPackage,
            {
                ...windowsPackage,
                id: 'mac-1',
                platform: 'macos',
                file_name: 'G-WORK-Desktop-3.1.0.dmg',
                changelog: null,
            },
        ])

        render(<ClientDownloadPage />)

        expect(await screen.findByRole('heading', { name: 'Windows' })).toBeInTheDocument()
        expect(screen.getByRole('heading', { name: 'macOS' })).toBeInTheDocument()
        expect(screen.getAllByRole('link', { name: /dsh\.clientDownloadPage\.download/ })).toHaveLength(2)
        const changelog = screen.getByText(/New features/)
        expect(changelog.textContent).toBe('New features\n\nBug fixes')
        expect(changelog.tagName).toBe('P')
        expect(changelog).toHaveClass('whitespace-pre-line')
    })

    it('distinguishes the Intel and Apple Silicon macOS builds', async () => {
        vi.mocked(getPublishedClientPackages).mockResolvedValue([
            {
                ...windowsPackage,
                id: 'mac-x64',
                platform: 'macos',
                arch: 'x64',
                file_name: 'G-WORK-Desktop-3.1.0-x64.dmg',
            },
            {
                ...windowsPackage,
                id: 'mac-arm64',
                platform: 'macos',
                arch: 'arm64',
                file_name: 'G-WORK-Desktop-3.1.0-arm64.dmg',
            },
        ])

        render(<ClientDownloadPage />)

        expect(await screen.findByText(/dsh\.clientDownloadPage\.archX64/)).toBeInTheDocument()
        expect(screen.getByText(/dsh\.clientDownloadPage\.archArm64/)).toBeInTheDocument()
    })

    it('shows the empty state when nothing is published', async () => {
        vi.mocked(getPublishedClientPackages).mockResolvedValue([])

        render(<ClientDownloadPage />)

        expect(await screen.findByText('dsh.clientDownloadPage.empty')).toBeInTheDocument()
    })

    it('uses G-WORK Desktop title and the system brand favicon', async () => {
        vi.mocked(getPublishedClientPackages).mockResolvedValue([])
        const previousTitle = document.title

        const { unmount } = render(<ClientDownloadPage />)

        expect(document.title).toBe('G-WORK Desktop')
        expect(document.querySelector("link[rel~='icon']")?.getAttribute('href')).toBe(
            '/api/v1/brand/favicon',
        )
        await screen.findByText('dsh.clientDownloadPage.empty')
        unmount()
        expect(document.title).toBe(previousTitle)
    })
})
