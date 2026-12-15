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
    sha256: 'a'.repeat(64),
    published: false,
    created_at: '2026-12-10T02:00:00',
    published_at: null,
    download_url: null,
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

        render(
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
                <ClientDownloadAdmin />
            </userContext.Provider>,
        )

        expect(await screen.findByText(installer.file_name)).toBeInTheDocument()
        expect(screen.getByText('dsh.clientDownloadForm.uploadedAt')).toBeInTheDocument()
        expect(screen.getByText(new Date(`${installer.created_at}Z`).toLocaleString())).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.publish' }))
        await waitFor(() => expect(setClientPackagePublished).toHaveBeenCalledWith('win-1', true))
        expect(await screen.findByRole('button', { name: 'dsh.clientDownloadForm.unpublish' })).toBeInTheDocument()
    })
})
