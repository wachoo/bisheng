import { afterEach, expect, it, vi } from 'vitest';
import request from '@/controllers/request';
import { getQaFile } from './index';

vi.mock('@/controllers/request', () => ({ default: { get: vi.fn() } }));
afterEach(() => vi.resetAllMocks());

it('routes every QA export part through the object proxy and preserves the signature', async () => {
    const query = '?X-Amz-Credential=a%2Fb&X-Amz-Signature=b%2Bc';
    vi.mocked(request.get).mockResolvedValueOnce({ file_list: [
        `https://storage.test:9000/custom-temp/first.xlsx${query}`,
        `/object/custom-temp/second.xlsx${query}`,
    ] });
    expect(await getQaFile('20')).toEqual([
        `/object/custom-temp/first.xlsx${query}`,
        `/object/custom-temp/second.xlsx${query}`,
    ]);
    expect(request.get).toHaveBeenCalledWith('/api/v1/knowledge/qa/export/20');
});

it('routes the import template through the same proxy', async () => {
    vi.mocked(request.get).mockResolvedValueOnce({ url: '/tmp-dir/qa_export_template.xlsx?sig=abc' });
    expect(await getQaFile('template')).toEqual(['/object/tmp-dir/qa_export_template.xlsx?sig=abc']);
    expect(request.get).toHaveBeenCalledWith('/api/v1/knowledge/qa/export/template');
});
