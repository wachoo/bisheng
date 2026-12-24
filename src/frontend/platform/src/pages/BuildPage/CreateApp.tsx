// @ts-strict-ignore
import { AssetContextFields, type AssetContextHandle } from "@/pages/CompanyBoards/AssetContextFields";
import { AssetDepartmentSetting } from "@/pages/CompanyBoards/AssetDepartment";
import { AssetHealth } from "@/components/AssetHealth";
import { Button, Input, Textarea } from '@bisheng/ui';
import AppAvator from "@/components/bs-comp/cardComponent/avatar";

import { Accordion } from "@/components/bs-ui/accordion";

import { Dialog,DialogClose,DialogContent,DialogFooter,DialogHeader,DialogTitle } from "@/components/bs-ui/dialog";

import Avator from "@/components/bs-ui/input/avator";
import { generateUUID } from "@/components/bs-ui/utils";
import AssistantSetting from "@/components/Pro/security/AssistantSetting";
import { locationContext } from "@/contexts/locationContext";
import { readTempsDatabase } from "@/controllers/API";
import { createAssistantsApi } from "@/controllers/API/assistant";
import { getAssistantModelConfig,getLlmDefaultModel } from "@/controllers/API/finetune";
import { copyReportTemplate,createWorkflowApi } from "@/controllers/API/workflow";
import { showApiError } from "@/controllers/request";
import { uploadFileWithProgress } from "@/modals/UploadModal/upload";
import { AppType,AppTypeToNum } from "@/types/app";
import type { AssistantRuntimeDriver } from '@/types/assistant';
import { forwardRef,useContext,useEffect,useImperativeHandle,useMemo,useRef,useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { applyNewWorkflowMemorySwitch } from "@/util/workflowMemory";
import { assistantRoleExample } from "./assistant/editAssistant/roleExample";
import { instantiateAssistantTemplate, type AssistantTemplateDraft } from './assistantTemplate';

type BuildAppType = Exclude<AppType, AppType.ALL>;
type AppDetails = { name: string; description: string; logo?: string; viewUrl?: string };
interface ModalProps {
    onSave?: (details: AppDetails, id: string, type: BuildAppType) => void | Promise<void>;
}
type ModalRef = {
    open: (type: AppType.FLOW | AppType.ASSISTANT, tempId?: number, driver?: AssistantRuntimeDriver) => void;
    edit: (type: BuildAppType, asset: { id: string; name: string; description?: string; logo?: string; viewUrl?: string; status?: number }) => void;
};

const CreateApp = forwardRef<ModalRef, ModalProps>(
    ({ onSave }, ref) => {
        const [open, setOpen] = useState(false);
        const [formData, setFormData] = useState<{ url: string; name: string; desc: string; viewUrl?: string }>({
            url: '',
            name: '',
            desc: '',
        });
        const [appType, setType] = useState<BuildAppType>(AppType.ASSISTANT);
        const [isEditMode, setIsEditMode] = useState(false); // edit mode
        const [detailsReadOnly, setDetailsReadOnly] = useState(false);
        const [online, setOnline] = useState(false);
        const [runtimeDriver, setRuntimeDriver] = useState<AssistantRuntimeDriver>('legacy');
        const [loading, setLoading] = useState(false);
        const [templateLoading, setTemplateLoading] = useState(false);
        const [avatarUploading, setAvatarUploading] = useState(false);
        const generation = useRef(0);
        const assistantDraft = useRef<AssistantTemplateDraft>({});
        const assetContext = useRef<AssetContextHandle>(null);
        const initialEditForm = useRef(formData);
        const submitting = useRef(false);
        const { t } = useTranslation('flow');
        const { appConfig } = useContext(locationContext);
        const securityRef = useRef<any>(null);

        const [appId, setAppId] = useState<string>('');

        useImperativeHandle(ref, () => ({
            open(type: AppType.FLOW | AppType.ASSISTANT, tempId?: number, driver: AssistantRuntimeDriver = 'legacy') {
                setRuntimeDriver(driver);
                ++generation.current;
                assistantDraft.current = {};
                submitting.current = false;
                setLoading(false);
                tempDataRef.current = null;
                setTemplateLoading(false);
                setAvatarUploading(false);
                setType(type);
                setIsEditMode(false);
                setDetailsReadOnly(false);
                setFormData({
                    url: '',
                    name: '',
                    desc: '',
                });
                if (tempId) {
                    void handleSelectTemplate(type, tempId);
                }
                setOpen(true);
                setAppId('');
            },
            edit(type, asset) {
                ++generation.current;
                assistantDraft.current = {};
                submitting.current = false;
                setLoading(false);
                setTemplateLoading(false);
                setAvatarUploading(false);
                setType(type);
                setIsEditMode(true);
                setDetailsReadOnly(type !== AppType.HOSTED_APP && asset.status === 2);
                setOnline(asset.status === 2);
                const details = { url: asset.logo ?? '', viewUrl: asset.viewUrl, name: asset.name, desc: asset.description ?? '' };
                initialEditForm.current = details;
                setFormData(details);
                setOpen(true);
                tempDataRef.current = null;
                setAppId(asset.id);
            },
        }));

        const tempDataRef = useRef<any>(null);
        useEffect(() => {
            const reset = () => {
                ++generation.current;
                tempDataRef.current = null;
                assistantDraft.current = {};
                submitting.current = false;
                setOpen(false);
                setLoading(false);
                setTemplateLoading(false);
            };
            window.addEventListener('bisheng:management-scope-changed', reset);
            const invalidate = () => { ++generation.current; };
            return () => {
                invalidate();
                window.removeEventListener('bisheng:management-scope-changed', reset);
            };
        }, []);

        const handleSelectTemplate = async (type: AppType, tempId: number) => {
            const request = generation.current;
            setTemplateLoading(true);
            try {
                const [template] = await readTempsDatabase(type, tempId);
                if (request !== generation.current) return;
                tempDataRef.current = JSON.parse(JSON.stringify(template));
                setFormData({ url: template.logo || '', name: `${template.name}-${generateUUID(5)}`, desc: template.description || '' });
            } catch (error) {
                if (request === generation.current) { setOpen(false); showApiError(error); }
            } finally {
                if (request === generation.current) setTemplateLoading(false);
            }
        }

        const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
            const { name, value } = e.target;
            setFormData(prev => ({ ...prev, [name]: value }));
        };

        // Handle form submission
        const navigate = useNavigate();
        const nameLimit = appType === AppType.HOSTED_APP ? 128 : 50;
        const initial = initialEditForm.current;
        const logoChanged = formData.url !== initial.url;
        const detailsChanged = !detailsReadOnly && (
            formData.name !== initial.name || formData.desc !== initial.desc || logoChanged
        );
        const invalidDetails = (!isEditMode || detailsChanged) && (
            !formData.name.trim() || formData.name.length > nameLimit || formData.desc.length > 1000
        );
        const busy = loading || templateLoading || avatarUploading;
        const handleSubmit = async (e: React.FormEvent) => {
            e.preventDefault();
            if (busy || submitting.current || invalidDetails) return;

            setLoading(true);
            submitting.current = true;
            const request = generation.current;
            try {
            if (isEditMode) {
                await assetContext.current.persist(appType, async () => {
                    if (detailsChanged) {
                        await onSave?.({
                            name: formData.name,
                            description: formData.desc,
                            ...(logoChanged && { logo: formData.url, viewUrl: formData.viewUrl }),
                        }, appId, appType);
                        if (request === generation.current) initialEditForm.current = formData;
                    }
                    return appId;
                });
                if (request === generation.current) setOpen(false);
                return;
            }

            const template = tempDataRef.current ? JSON.parse(JSON.stringify(tempDataRef.current)) : null;
            if (template) {
                if (AppType.ASSISTANT === appType) {
                    const id = await assetContext.current.persist("assistant", () =>
                        instantiateAssistantTemplate(template.data, formData, assistantDraft.current, runtimeDriver));
                    if (request === generation.current) { setOpen(false); navigate('/assistant/' + id); }
                    return;
                }
                if (AppType.FLOW === appType) {
                    for (let i = 0; i < template.data.nodes.length; i++) {
                        const node = template.data.nodes[i];
                        await copyReportTemplate(node.data)
                        if (request !== generation.current) return;
                    }

                    const [workflow, assistant] = await Promise.all([getLlmDefaultModel(), getAssistantModelConfig()])
                    const workflowModelId = workflow.model_id;
                    const assistantModelId = assistant.llm_list.find(item => item.default)?.model_id;
                    if (request !== generation.current) return;
                    delete template.data.source;

                    template.data.nodes.forEach(node => {
                        if (['rag', 'llm', 'agent', 'qa_retriever'].includes(node.data.type)) {
                            node.data.group_params.forEach(group =>
                                group.params.forEach(param => {
                                    if (param.type === 'bisheng_model') {
                                        param.value = workflowModelId;
                                    } else if (param.type === 'agent_model') {
                                        param.value = assistantModelId;
                                    } else if (param.type === 'knowledge_select_multi' && param.value.type !== 'tmp') {
                                        param.value.value = [];
                                    } else if (param.type === 'qa_select_multi') {
                                        param.value = [];
                                    } else if (param.type === 'add_tool') {
                                        param.value = [];
                                    }
                                })
                            )
                        }
                    })
                    applyNewWorkflowMemorySwitch(template.data.nodes);
                    const id = await assetContext.current.persist("flow", async () => (await createWorkflowApi(formData.name, formData.desc, formData.url, template)).id);
                    if (id && request === generation.current) navigate('/flow/' + id);
                }
            } else {
                if (appType === AppType.ASSISTANT) {
                    const id = await assetContext.current.persist("assistant", async () =>
                        (await createAssistantsApi(formData.name, formData.desc, formData.url, runtimeDriver)).id);
                    if (id && request === generation.current) {
                        //@ts-ignore
                        window.assistantCreate = true // Mark the created assistant
                        navigate('/assistant/' + id)
                    }
                } else {
                    if (appId) return navigate('/flow/' + appId);
                    const id = await assetContext.current.persist("flow", async () => (await createWorkflowApi(formData.name, formData.desc, formData.url)).id);
                    if (id && request === generation.current) {
                        const navigateToFlow = (id) => navigate(`/flow/${id}`);
                        if (!(appConfig.commercialControls ?? appConfig.isPro) || !securityRef.current) return navigateToFlow(id);

                        setAppId(String(id));
                        const securityCreated = await securityRef.current.create(id);
                        if (securityCreated) navigateToFlow(id);
                    }
                }
            }
            } catch (error) {
                showApiError(error);
            } finally {
                if (request === generation.current) {
                    submitting.current = false;
                    setLoading(false);
                }
            }
        };

        const uploadAvator = async (file: File) => {
            const request = generation.current;
            setAvatarUploading(true);
            try {
                const res = await uploadFileWithProgress(file, () => {}, 'icon');
                if (request === generation.current && res?.relative_path) {
                    setFormData(prev => ({ ...prev, url: res.relative_path, viewUrl: res.file_path }));
                }
            } finally {
                if (request === generation.current) setAvatarUploading(false);
            }
        };

        const previewAvatar = useMemo(() =>
            formData.url ? __APP_ENV__.BASE_URL + (formData.viewUrl || formData.url) : '',
            [formData.url, formData.viewUrl]);
        const avatarLabel = t(isEditMode ? 'appAvatar' : appType === AppType.ASSISTANT ? 'assistantAvatar' : 'workflowAvatar');

        return (
            <Dialog open={open} onOpenChange={(value) => { if (!value) ++generation.current; setOpen(value); }}>
                <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto bg-background-login">
                    <DialogHeader>
                        <DialogTitle>{isEditMode ? t('editAppDetails') : t('create') + t(appType === AppType.FLOW ? 'workflow' : runtimeDriver === 'workstation' ? 'assistantV2' : 'assistant')}</DialogTitle>
                    </DialogHeader>
                    <div className="flex flex-col mt-2">
                        {detailsReadOnly && <p className="mb-4 text-sm text-muted-foreground">{t('onlineAppDetailsReadOnly')}</p>}
                        <div className="mb-6">
                            <p className="bisheng-label">{avatarLabel}</p>
                            <Avator value={previewAvatar} label={avatarLabel} className="mt-3" onChange={uploadAvator} disabled={detailsReadOnly || busy}>
                                <AppAvator id={6} flowType={AppTypeToNum[appType]} className="size-8"></AppAvator>
                            </Avator>
                        </div>
                        <div className="mb-6">
                            <label htmlFor="name" className="bisheng-label">
                                {t(isEditMode ? 'appName' : appType === AppType.ASSISTANT ? 'build_assistantName' : 'name')}
                                <span className="bisheng-tip">*</span>
                            </label>
                            <Input id="name" name="name" maxLength={nameLimit} showCount placeholder={isEditMode ? undefined : t(appType === AppType.ASSISTANT ? 'giveAssistantAName' : 'giveWorkflowAName')} value={formData.name} onChange={handleChange} readOnly={detailsReadOnly || loading} className={"mt-3"} />
                            {invalidDetails && formData.name.length > nameLimit && appType !== AppType.HOSTED_APP && (
                                <p className="bisheng-tip mt-1">{t(appType === AppType.ASSISTANT ? 'maxNameLengthAssistant' : 'maxNameLengthWorkflow')}</p>
                            )}
                        </div>
                        <div className="mb-6">
                            <label htmlFor="desc" className="bisheng-label">
                                {t(!isEditMode && appType === AppType.ASSISTANT ? 'build_roleAndTasks' : 'description')}
                            </label>
                            <Textarea id="desc" name="desc" placeholder={isEditMode ? undefined : appType === AppType.ASSISTANT ? assistantRoleExample() : t('enterWorkflowDescription')} maxLength={1000} value={formData.desc} onChange={handleChange} readOnly={detailsReadOnly || loading} textareaClassName={"mt-3 min-h-32 pt-3"} showCount />
                        </div>
                        <AssetContextFields ref={assetContext} assetKey={isEditMode ? appType + ":" + appId : undefined} />
                        {isEditMode && appId && <AssetDepartmentSetting assetId={appType + ":" + appId} assetName={initial.name} />}
                        {isEditMode && appId && online && <AssetHealth assetKey={`${appType}:${appId}`} />}
                    </div>
                    {/* Workflow Security Review */}
                    <div className={isEditMode ? '' : 'hidden'}>
                        {(appConfig.commercialControls ?? appConfig.isPro) && appType === AppType.FLOW && <Accordion type="multiple" className="w-full">
                            <AssistantSetting ref={securityRef} id={appId} type={5} />
                        </Accordion>}
                    </div>
                    <DialogFooter>
                        <DialogClose asChild>
                            <Button variant="outlined" type="button" onClick={() => setFormData({ name: '', desc: '', url: '' })} color="default">
                                {t('cancel')}
                            </Button>
                        </DialogClose>
                        <Button disabled={busy || invalidDetails} type="submit" onClick={handleSubmit} loading={busy}>
                            {t(isEditMode ? 'save' : 'create')}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        );
    });

export default CreateApp;
