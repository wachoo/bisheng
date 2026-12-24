import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ClientDownloadAdmin } from '@/pages/DshPage/client-download/ClientDownloadAdmin'
import { userContext } from '@/contexts/userContext'
import {
    getAdminClientPackages,
    setClientPackagePublished,
    updateClientPackage,
    uploadClientPackage,
    type ClientPackageAdmin,
} from '@/controllers/API/clientPackages'
import { useClientPackageUploads } from '@/store/clientPackageUploads'
import { selectOption } from '@/test/test-utils'

vi.mock('@/controllers/API/clientPackages', () => ({
    getAdminClientPackages: vi.fn(),
    uploadClientPackage: vi.fn(),
    setClientPackagePublished: vi.fn(),
    updateClientPackage: vi.fn(),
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
    changelog: null,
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
        const frame = screen.getByTitle('dsh.clientDownloadPreview.title')
        expect(frame.tagName).toBe('IFRAME')
        expect(frame).toHaveAttribute('src', downloadUrl)
        const links = screen.getAllByRole('link')
        expect(links).toHaveLength(1)
        expect(links[0]).toHaveAccessibleName('dsh.clientDownloadPreview.openPage')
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

    it('edits installer metadata from icon-only row actions', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([installer])
        vi.mocked(updateClientPackage).mockResolvedValue({ ...installer, version: '3.2.0' })

        renderAdmin()

        await screen.findByText(installer.file_name)
        const editButton = screen.getByRole('button', { name: 'dsh.clientDownloadForm.edit' })
        const deleteButton = screen.getByRole('button', { name: 'dsh.clientDownloadForm.delete' })
        expect(deleteButton).toHaveTextContent('')
        fireEvent.click(editButton)
        expect(await screen.findByRole('dialog')).toBeInTheDocument()
        fireEvent.change(screen.getByRole('textbox', { name: 'dsh.clientDownloadForm.version' }), {
            target: { value: '3.2.0' },
        })
        fireEvent.change(screen.getByRole('textbox', { name: 'dsh.clientDownloadForm.changelog' }), {
            target: { value: 'New features\n\nBug fixes\n- Faster startup' },
        })
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.save' }))

        await waitFor(() =>
            expect(updateClientPackage).toHaveBeenCalledWith('win-1', {
                platform: 'windows',
                arch: 'x64',
                version: '3.2.0',
                changelog: 'New features\n\nBug fixes\n- Faster startup',
            }),
        )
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

    it('uses the architecture of the selected G-WORK Mac build when uploading', async () => {
        vi.mocked(getAdminClientPackages).mockResolvedValue([])
        vi.mocked(uploadClientPackage).mockResolvedValue(installer)
        renderAdmin()
        await selectOption('dsh.clientDownloadForm.platform', 'macOS')

        const dropZone = screen.getByRole('button', { name: /dsh\.clientDownloadForm\.dropHere/ })
        const file = new File(['installer'], 'g-work-mac-arm64-1.6.0.dmg')
        fireEvent.drop(dropZone, { dataTransfer: { files: [file] } })
        fireEvent.change(screen.getByPlaceholderText('3.1.0'), { target: { value: '1.6.0' } })
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.upload' }))

        await waitFor(() => expect(useClientPackageUploads.getState().tasks[0]?.status).toBe('success'))
        expect(vi.mocked(uploadClientPackage).mock.calls[0][0]).toMatchObject({ platform: 'macos', arch: 'arm64', file })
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
})
