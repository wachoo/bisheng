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
    version: '3.1.0',
    file_name: 'G-WORK-Desktop-3.1.0.exe',
    size: 120 * 1024 * 1024,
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
            { ...windowsPackage, id: 'mac-1', platform: 'macos', file_name: 'G-WORK-Desktop-3.1.0.dmg' },
        ])

        render(<ClientDownloadPage />)

        expect(await screen.findByRole('heading', { name: 'Windows' })).toBeInTheDocument()
        expect(screen.getByRole('heading', { name: 'macOS' })).toBeInTheDocument()
        expect(screen.getAllByRole('link', { name: /dsh\.clientDownloadPage\.download/ })).toHaveLength(2)
    })

    it('shows the empty state when nothing is published', async () => {
        vi.mocked(getPublishedClientPackages).mockResolvedValue([])

        render(<ClientDownloadPage />)

        expect(await screen.findByText('dsh.clientDownloadPage.empty')).toBeInTheDocument()
    })
})
