import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ClientDownloadAdmin } from '@/pages/DshPage/client-download/ClientDownloadAdmin'
import { userContext } from '@/contexts/userContext'
import {
    getAdminClientPackages,
    setClientPackagePublished,
    type ClientPackageAdmin,
} from '@/controllers/API/clientPackages'

vi.mock('@/controllers/API/clientPackages', () => ({
    getAdminClientPackages: vi.fn(),
    uploadClientPackage: vi.fn(),
    setClientPackagePublished: vi.fn(),
    deleteClientPackage: vi.fn(),
}))

const installer: ClientPackageAdmin = {
    id: 'win-1',
    platform: 'windows',
    arch: 'x64',
    version: '3.1.0',
    file_name: 'G-WORK-Desktop-3.1.0.exe',
    size: 120 * 1024 * 1024,
    published: false,
    created_at: '2026-12-10T02:00:00',
    published_at: null,
    download_url: null,
}

function renderAdmin(downloadUrl: string | null = null) {
    return render(
        <userContext.Provider
            value={{
                user: { user_id: 1, user_name: 'admin', role: 'admin', tenant_id: 1 },
                setUser: vi.fn(),
                savedComponents: [],
                addSavedComponent: vi.fn(),
                checkComponentsName: vi.fn(),
                delComponent: vi.fn(),
            }}
        >
            <ClientDownloadAdmin downloadUrl={downloadUrl} />
        </userContext.Provider>,
    )
}

describe('ClientDownloadAdmin', () => {
    beforeEach(() => {
        vi.clearAllMocks()
    })

    it('publishes an installer and reflects the new state', async () => {
        let published = false
        vi.mocked(getAdminClientPackages).mockImplementation(async () => [{ ...installer, published }])
        vi.mocked(setClientPackagePublished).mockImplementation(async (_id, value) => {
            published = value
            return { ...installer, published }
        })

        renderAdmin()

        expect(await screen.findByText(installer.file_name)).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.publish' }))
        await waitFor(() => expect(setClientPackagePublished).toHaveBeenCalledWith('win-1', true))
        expect(await screen.findByRole('button', { name: 'dsh.clientDownloadForm.unpublish' })).toBeInTheDocument()
    })

    it('shows a preview window with refresh and a download address link', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])
        const downloadUrl = 'https://downloads.test/enterprise/'

        renderAdmin(downloadUrl)

        expect(
            await screen.findByRole('heading', { name: 'dsh.clientDownloadPreview.title' }),
        ).toBeInTheDocument()
        const frame = screen.getByTitle('dsh.clientDownloadPreview.title')
        expect(frame.tagName).toBe('IFRAME')
        expect(frame).toHaveAttribute('src', downloadUrl)
        const links = screen.getAllByRole('link')
        expect(links).toHaveLength(1)
        expect(links[0]).toHaveAccessibleName('dsh.downloadAddress')
        expect(links[0]).toHaveAttribute('href', downloadUrl)
        expect(links[0]).toHaveAttribute('target', '_blank')

        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadPreview.title' }))
        const refreshedFrame = screen.getByTitle('dsh.clientDownloadPreview.title')
        expect(refreshedFrame).not.toBe(frame)
        expect(refreshedFrame).toHaveAttribute('src', downloadUrl)
    })

    it('shows the preview empty state when no download address is configured', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])

        renderAdmin(null)

        expect(await screen.findByText('dsh.clientDownloadPreview.empty')).toBeInTheDocument()
        expect(screen.queryByRole('link')).toBeNull()
    })
})
