// @ts-strict-ignore
import { SearchInput } from '@bisheng/ui';
import { FlowIcon, HelperIcon } from "@/components/bs-icons/app";
import { readTempsDatabase } from "@/controllers/API";
import { showApiError } from "@/controllers/request";
import { AppType, AppTypeToNum } from "@/types/app";
import type { AssistantRuntimeDriver } from '@/types/assistant';
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "../../bs-ui/sheet";
import CardComponent from "../cardComponent";
import AppAvator from "../cardComponent/avatar";

/** 应用模板选择 */
interface AppTempSheetProps {
    children: React.ReactNode;
    onSelect: (type: AppType, templateId?: number, driver?: AssistantRuntimeDriver) => void;
    enableRemoteDify?: boolean;
}

function DifyIcon() {
    return <img src={`${import.meta.env.BASE_URL.replace(/\/$/, '')}/icons/dify.png`} className="size-6 shrink-0" alt="" />;
}

const categories = [
    { value: AppType.FLOW, label: 'workflow', Icon: FlowIcon },
    { value: 'legacy', label: 'assistant', Icon: HelperIcon },
    { value: 'workstation', label: 'assistantV2', Icon: HelperIcon },
    { value: AppType.REMOTE_DIFY, label: 'bs:remoteDify.typeName', Icon: DifyIcon },
] as const;

export default function AppTempSheet({ children, onSelect, enableRemoteDify = false }: AppTempSheetProps) {
    const [open, setOpen] = useState(false)
    const [selectedCategory, setCategory] = useState<typeof categories[number]['value']>(AppType.FLOW);
    const category = !enableRemoteDify && selectedCategory === AppType.REMOTE_DIFY ? AppType.FLOW : selectedCategory;
    const remoteDify = category === AppType.REMOTE_DIFY;
    const type = remoteDify ? AppType.REMOTE_DIFY : category === AppType.FLOW ? AppType.FLOW : AppType.ASSISTANT;
    const driver = category === 'legacy' || category === 'workstation' ? category : undefined;
    const { t } = useTranslation('flow')
    const createDesc = useMemo(() => {
        const descs = {
            [AppType.ASSISTANT]: {
                title: t(driver === 'workstation' ? 'customAssistantV2' : 'customAssistant'),
                desc: <>
                    <p>{t('createAppWithNoCode')}</p>
                    <p>{t(driver === 'workstation' ? 'assistantV2UsesTools' : 'assistantCanUseSkillsAndTools')}</p>
                </>
            },
            [AppType.REMOTE_DIFY]: {
                title: t('bs:remoteDify.createTitle'),
                desc: <span className="break-normal">{t('bs:remoteDify.urlHint')}</span>
            },
            [AppType.FLOW]: {
                title: t('customWorkflow'),
                desc: t('simpleNodeOrchestration')
            }
        }
        return descs[type]
    }, [type, driver, t])

    const [keyword, setKeyword] = useState(' ')
    const [templates, setTemplates] = useState([]);
    const generation = useRef(0);

    useEffect(() => {
        const reset = () => { ++generation.current; setTemplates([]); setOpen(false); };
        window.addEventListener('bisheng:management-scope-changed', reset);
        return () => window.removeEventListener('bisheng:management-scope-changed', reset);
    }, []);

    useEffect(() => {
        const request = ++generation.current;
        setTemplates([]);
        setKeyword('');
        if (!open || remoteDify) return;
        readTempsDatabase(type).then(res => {
            if (request === generation.current) setTemplates(res);
        }).catch(error => {
            if (request === generation.current) showApiError(error);
        });
        const invalidate = () => { ++generation.current; };
        return invalidate;
    }, [type, open, remoteDify])

    const options = useMemo(() => {
        return templates.filter(el => el.name.toLowerCase().includes(keyword.toLowerCase()))
    }, [keyword, templates])

    return <Sheet open={open} onOpenChange={setOpen}>
        <SheetTrigger asChild>
            {children}
        </SheetTrigger>
        <SheetContent className="sm:min-w-[966px] ">
            <div className="app-sheet flex h-full" onClick={e => e.stopPropagation()}>
                <div className="w-fit p-6">
                    <SheetTitle>{t('appTemplate')}</SheetTitle>
                    <SheetDescription>{t('chooseTemplateOrCreateBlank')}</SheetDescription>
                    <SearchInput disabled={remoteDify} value={keyword} placeholder={t('search')} onChange={(e) => setKeyword(e.target.value)} className={"my-6"} />
                    {/* type */}
                    <div className="mt-4">
                        {categories.filter(({ value }) => enableRemoteDify || value !== AppType.REMOTE_DIFY).map(({ value, label, Icon }) => (
                            <button key={value} type="button" aria-pressed={category === value}
                                className={`flex w-full items-center gap-2 px-4 py-2 rounded-md cursor-pointer hover:bg-muted-foreground/10 transition-all duration-200 mb-2 ${category === value ? 'bg-muted-foreground/10' : ''}`}
                                onClick={() => setCategory(value)}>
                                <Icon />
                                <span>{t(label)}</span>
                            </button>
                        ))}
                    </div>
                    {/* Hosted app: not a template category — a shortcut to the
                        "write your own code and deploy it" tutorial. Opens in a new
                        tab so the drawer / builder stays put. */}
                    <div className="mt-4 pt-4 border-t border-border w-[210px]">
                        <div
                            className="group flex flex-col gap-1.5 px-4 py-3 rounded-lg cursor-pointer border border-dashed border-border transition-all hover:border-primary/60 hover:bg-primary/5"
                            onClick={() => window.open('/tutorial/hosted-app.html', '_blank', 'noopener')}
                        >
                            <div className="flex items-center gap-2 text-sm font-medium">
                                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-primary shrink-0">
                                    <rect x="3" y="4" width="18" height="16" rx="2" />
                                    <polyline points="8 9 11 12 8 15" />
                                    <line x1="14" y1="15" x2="16" y2="15" />
                                </svg>
                                <span>{t('hostedApp')}</span>
                            </div>
                            <span className="text-xs text-muted-foreground leading-snug">{t('hostedAppDesc')}</span>
                            <span className="text-xs font-medium text-primary group-hover:underline">{t('viewTutorial')} →</span>
                        </div>
                    </div>
                </div>
                <div className="flex-1 min-w-[696px] bg-[#fff] dark:bg-[#030712] p-5 pt-12 h-full flex flex-wrap gap-1.5 overflow-y-auto scrollbar-hide content-start">
                    <CardComponent
                        id={0}
                        type="sheet"
                        data={null}
                        title={createDesc.title}
                        description={createDesc.desc}
                        logo={remoteDify ? <DifyIcon /> : undefined}
                        onClick={() => { onSelect(type, undefined, driver); setOpen(false) }}
                    ></CardComponent>
                    {
                        !remoteDify && options.map((flow, i) => (
                            <CardComponent key={i}
                                id={i + 1}
                                data={flow}
                                logo={<AppAvator id={flow.name} flowType={AppTypeToNum[type]} url={flow.logo} />}
                                title={flow.name}
                                description={flow.description}
                                type="sheet"
                                footer={null}
                                onClick={() => { onSelect(type, flow.id, driver); setOpen(false) }}
                            />
                        ))
                    }
                </div>
            </div>
        </SheetContent>
    </Sheet>
};
