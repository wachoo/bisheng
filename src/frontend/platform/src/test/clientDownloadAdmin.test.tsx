import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ClientDownloadAdmin } from '@/pages/DshPage/client-download/ClientDownloadAdmin'
import { userContext } from '@/contexts/userContext'
import {
    getAdminClientPackages,
    setClientPackagePublished,
    uploadClientPackage,
    type ClientPackageAdmin,
} from '@/controllers/API/clientPackages'
import { useClientPackageUploads } from '@/store/clientPackageUploads'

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
    has_published_conflict: false,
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
        useClientPackageUploads.setState({ tasks: [], revision: 0 })
    })

    it('publishes an installer with a switch and reflects the new state', async () => {
        let published = false
        vi.mocked(getAdminClientPackages).mockImplementation(async () => [{ ...installer, published }])
        vi.mocked(setClientPackagePublished).mockImplementation(async (_id, value) => {
            published = value
            return { ...installer, published }
        })

        renderAdmin()

        expect(await screen.findByText(installer.file_name)).toBeInTheDocument()
        expect(screen.getByText('dsh.clientDownloadForm.uploadedAt')).toBeInTheDocument()
        expect(screen.getByText(new Date(`${installer.created_at}Z`).toLocaleString())).toBeInTheDocument()
        const publishSwitch = screen.getByRole('switch', { name: 'dsh.clientDownloadForm.publish' })
        expect(publishSwitch).toHaveAttribute('aria-checked', 'false')
        fireEvent.click(publishSwitch)
        await waitFor(() => expect(setClientPackagePublished).toHaveBeenCalledWith('win-1', true))
        const publishedSwitch = await screen.findByRole('switch', { name: 'dsh.clientDownloadForm.unpublish' })
        expect(publishedSwitch).toHaveAttribute('aria-checked', 'true')
    })

    it('shows a preview window linking to the configured client download address', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])
        const downloadUrl = 'https://downloads.test/enterprise/'

        renderAdmin(downloadUrl)

        expect(
            await screen.findByRole('heading', { name: 'dsh.clientDownloadPreview.title' }),
        ).toBeInTheDocument()
        expect(screen.getByText('dsh.downloadAddress')).toBeInTheDocument()
        const frame = screen.getByTitle('dsh.clientDownloadPreview.title')
        expect(frame.tagName).toBe('IFRAME')
        expect(frame).toHaveAttribute('src', downloadUrl)
        const links = screen.getAllByRole('link')
        expect(links).toHaveLength(1)
        expect(links[0]).toHaveAccessibleName('dsh.clientDownloadPreview.open')
        expect(links[0]).toHaveAttribute('href', downloadUrl)
        expect(links[0]).toHaveAttribute('target', '_blank')
    })

    it('shows the preview empty state when no download address is configured', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])

        renderAdmin(null)

        expect(await screen.findByText('dsh.clientDownloadPreview.empty')).toBeInTheDocument()
        expect(screen.queryByRole('link')).toBeNull()
    })

    it('blocks publishing a conflicting version until the old record is resolved', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([
            { ...installer, published: false, has_published_conflict: true },
        ])

        renderAdmin()

        expect(await screen.findByText('dsh.clientDownloadForm.versionConflictHint')).toBeInTheDocument()
        expect(screen.getByRole('switch', { name: 'dsh.clientDownloadForm.publish' })).toBeDisabled()
        expect(screen.getByRole('button', { name: 'dsh.clientDownloadForm.delete' })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'dsh.clientDownloadForm.unpublish' })).toBeNull()
    })

    it('accepts a dropped installer and reports background upload progress', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])
        let resolveUpload!: (value: ClientPackageAdmin) => void
        vi.mocked(uploadClientPackage).mockImplementation(
            () => new Promise<ClientPackageAdmin>((resolve) => { resolveUpload = resolve }),
        )

        renderAdmin()

        const dropZone = await screen.findByRole('button', { name: /dsh\.clientDownloadForm\.dropHere/ })
        const file = new File([new Uint8Array(1024)], 'G-WORK-Desktop-3.1.0.exe', {
            type: 'application/octet-stream',
        })
        fireEvent.drop(dropZone, { dataTransfer: { files: [file] } })
        expect(screen.getByText(file.name)).toBeInTheDocument()
        fireEvent.change(screen.getByPlaceholderText('3.1.0'), { target: { value: '3.1.0' } })
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.upload' }))

        await waitFor(() => expect(uploadClientPackage).toHaveBeenCalledTimes(1))
        const [payload, options] = vi.mocked(uploadClientPackage).mock.calls[0]
        expect(payload).toMatchObject({ platform: 'windows', arch: 'x64', version: '3.1.0', file })
        const task = () => useClientPackageUploads.getState().tasks[0]
        expect(task()).toMatchObject({ file_name: file.name, progress: 0, status: 'uploading' })

        act(() => options?.onProgress?.(40))
        expect(task()).toMatchObject({ progress: 40, status: 'uploading' })
        act(() => options?.onProgress?.(100))
        expect(task()).toMatchObject({ progress: 100, status: 'processing' })
        act(() => resolveUpload(installer))
        await waitFor(() => expect(task()).toMatchObject({ progress: 100, status: 'success' }))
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
