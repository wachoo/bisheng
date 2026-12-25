import { getQaFile } from '@/controllers/API';
import request, { showApiError } from '@/controllers/request';
import { notification } from '@bisheng/ui';
import { useTranslation } from 'react-i18next';

export function useQaDownload() {
    const { t } = useTranslation('knowledge');
    return async (id: string, name: string) => {
        const invalidFile = () => notification.open({ type: 'error', description: t('fileLoadFailed') });
        try {
            const paths = await getQaFile(id);
            if (!paths.length) return invalidFile();
            for (const [index, path] of paths.entries()) {
                const data = await request.get<unknown, ArrayBuffer>(path, { responseType: 'arraybuffer' });
                // A gateway fallback can return HTML with status 200. XLSX starts with a ZIP local header.
                if (data.byteLength < 4 || new DataView(data).getUint32(0) !== 0x504b0304) return invalidFile();
                const link = document.createElement('a');
                link.href = URL.createObjectURL(new Blob([data], {
                    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                }));
                link.download = paths.length === 1 ? name : name.replace(/\.xlsx$/i, `_${index + 1}.xlsx`);
                link.click();
                setTimeout(() => URL.revokeObjectURL(link.href), 0);
            }
        } catch (error) {
            showApiError(error);
        }
    };
}
