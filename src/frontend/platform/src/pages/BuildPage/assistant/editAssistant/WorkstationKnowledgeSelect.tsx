import { Tabs } from '@bisheng/ui';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import MultiSelect from '@/components/bs-ui/select/multi';
import { readFileLibDatabase } from '@/controllers/API';
import { getSelectableKnowledgeSpacesApi } from '@/controllers/API/knowledgeSpace';
import { showApiError } from '@/controllers/request';

type Source = 'file' | 'qa' | 'space';
type Selection = { value: number; label: string; type: Source };

export default function WorkstationKnowledgeSelect({ value, onChange, children }: {
    value: Selection[];
    onChange: (selected: Selection[]) => void;
    children?: (refresh: () => void) => ReactNode;
}) {
    const { t } = useTranslation();
    const [opened, setOpened] = useState(false);
    const [tab, setTab] = useState<Source>('file');
    const [search, setSearch] = useState('');
    const libraries = useInfiniteQuery({
        queryKey: ['assistant-workstation-libraries', tab, search],
        enabled: opened && tab !== 'space',
        queryFn: ({ pageParam = null }) => readFileLibDatabase({
            cursor: pageParam, pageSize: 60, name: search, type: tab === 'qa' ? 1 : 0, action: 'use',
        }),
        getNextPageParam: page => page.next_cursor ?? undefined,
        cacheTime: 0,
        onError: showApiError,
    });
    const spaces = useQuery({
        queryKey: ['assistant-workstation-spaces'], queryFn: getSelectableKnowledgeSpacesApi,
        enabled: opened && tab === 'space', cacheTime: 0, onError: showApiError,
    });
    const rows = tab === 'space'
        ? (spaces.data ?? []).filter(item => item.name.toLowerCase().includes(search.toLowerCase()))
        : libraries.data?.pages.flatMap(page => page.data) ?? [];
    // The shared picker keeps its scroll observer for the lifetime of the open menu.
    const loadMore = useRef<() => void>();
    loadMore.current = () => {
        if (tab !== 'space' && libraries.hasNextPage && !libraries.isFetching) void libraries.fetchNextPage();
    };
    return <MultiSelect
        id="knowledge-select" multiple value={value.map(item => ({ value: String(item.value), label: item.label }))}
        options={rows.map(item => ({ value: String(item.id), label: item.name }))}
        placeholder={t('build.selectKnowledgeBase')} searchPlaceholder={t('build.searchBaseName')}
        searchInputProps={{ value: search, onChange: event => setSearch(event.target.value) }}
        tabs={<Tabs activeKey={tab} className="mb-2" items={[
            { key: 'file', label: t('build.documentKnowledgeBase') },
            { key: 'qa', label: t('lib.qaData') },
            { key: 'space', label: t('build.knowledgeSpace') },
        ]} onChange={key => { setTab(key as Source); setSearch(''); }} />}
        onLoad={() => { setOpened(true); setTab('file'); setSearch(''); }}
        onScrollLoad={() => loadMore.current?.()}
        onChange={items => onChange(items.map(item => value.find(old => String(old.value) === item.value)
            ?? { value: Number(item.value), label: item.label, type: tab }))}
    >
        {children?.(() => { void (tab === 'space' ? spaces.refetch() : libraries.refetch()); })}
    </MultiSelect>;
}
