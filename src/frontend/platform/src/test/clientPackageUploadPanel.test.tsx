import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { ClientPackageUploadPanel } from '@/components/ClientPackageUploadPanel'
import { useClientPackageUploads } from '@/store/clientPackageUploads'

const task = {
    id: 'upload-1',
    file_name: 'G-WORK-Desktop-3.1.0.exe',
    platform: 'windows' as const,
    arch: 'x64' as const,
    version: '3.1.0',
    size: 1024,
    progress: 42,
    status: 'uploading' as const,
    error: null,
    has_published_conflict: false,
    created_at: 1,
}

describe('ClientPackageUploadPanel', () => {
    beforeEach(() => {
        useClientPackageUploads.setState({ tasks: [], revision: 0 })
    })

    it('shows progress and keeps finished tasks clearable', () => {
        useClientPackageUploads.setState({ tasks: [task] })
        render(<ClientPackageUploadPanel />)

        expect(screen.getByRole('complementary', { name: 'dsh.clientDownloadForm.uploadTasks' })).toBeInTheDocument()
        expect(screen.getByText(task.file_name)).toBeInTheDocument()
        expect(screen.getByText('dsh.clientDownloadForm.uploading')).toBeInTheDocument()
        expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '42')

        act(() => useClientPackageUploads.getState().markSuccess(task.id, true))
        expect(screen.getByText('dsh.clientDownloadForm.uploaded')).toBeInTheDocument()
        expect(screen.getByText('dsh.clientDownloadForm.versionConflictHint')).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'dsh.clientDownloadForm.clearFinished' }))
        expect(screen.queryByRole('complementary')).toBeNull()
    })
})
