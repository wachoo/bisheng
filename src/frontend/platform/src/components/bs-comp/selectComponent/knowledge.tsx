import MultiSelect from '@/components/bs-ui/select/multi';
import { Tabs } from '@bisheng/ui';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useKnowledgeCandidates } from './useKnowledgeCandidates';

type Source = 'space' | 'qa';
interface KnowledgeOption {
    value: string | number;
    label: string;
    type?: string;
}
interface KnowledgeSelectProps {
    type?: 'file' | 'qa' | 'space' | 'all';
    multiple?: boolean;
    className?: string;
    value: KnowledgeOption[];
    disabled?: boolean;
    enableSpace?: boolean;
    errorKeys?: string[];
    onChange: (value: KnowledgeOption[]) => void;
    children?: (refresh: () => void) => React.ReactNode;
}

export default function KnowledgeSelect({ type = 'all', multiple = false, className = '', value,
    disabled = false, enableSpace = false, errorKeys = [], onChange, children }: KnowledgeSelectProps) {
    const { t } = useTranslation();
    const initialTab = type === 'qa' ? 'qa' : 'space';
    const [tab, setTab] = useState<Source>(initialTab);
    const candidates = useKnowledgeCandidates(tab);
    const saved = new Map(value.map(item => [String(item.value), item]));
    const options = candidates.options.map(item => ({ ...item, value: String(item.value) }));
    const handleChange = (values: { value: string; label: string }[]) => onChange(values.map(item =>
        saved.get(String(item.value)) ?? candidates.options.find(option => String(option.value) === item.value) ?? { ...item, type: tab }
    ));
    const handleTabChange = (key: string) => {
        candidates.search('');
        setTab(key as Source);
    };
    // MultiSelect keeps the initial scroll observer until the menu closes.
    const loadMore = useRef(candidates.loadMore);
    loadMore.current = candidates.loadMore;
    return <MultiSelect
        id="knowledge-select"
        tabs={type === 'all' && !enableSpace ? <Tabs activeKey={tab} className="mb-2" onChange={handleTabChange}
            items={[{ key: 'space', label: t('build.knowledgeSpace') }, { key: 'qa', label: t('lib.qaData') }]} /> : null}
        multiple={multiple} className={className} value={value.map(item => ({ ...item, value: String(item.value) }))} disabled={disabled}
        errorKeys={errorKeys} options={options} placeholder={t('build.selectKnowledgeBase')}
        searchPlaceholder={t('build.searchBaseName')} onChange={handleChange}
        searchInputProps={{ value: candidates.keyword, onChange: event => candidates.search(event.target.value) }}
        onLoad={() => tab === initialTab ? candidates.refresh() : handleTabChange(initialTab)}
        onScrollLoad={() => loadMore.current()}
    >{children?.(candidates.refresh)}</MultiSelect>;
}
