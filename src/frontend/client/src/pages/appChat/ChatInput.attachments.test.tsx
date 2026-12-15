import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import ChatInput from './ChatInput';
import { emitAreaTextEvent, EVENT_TYPE } from './useAreaText';

const mockSubmit = jest.fn();
const mockUpload = jest.fn();
let mockFlowType = 5;
let mockFiles: { name: string }[] = [];
beforeEach(() => { mockFlowType = 5; mockFiles = []; });
jest.mock('@bisheng/chat', () => ({
  ...jest.requireActual('../../../../packages/chat/src/components/AssistantAttachments'),
  ...jest.requireActual('../../../../packages/chat/src/components/ConversationComposer'),
}));
jest.mock('~/api/request', () => ({ postMultiPart: (...args: unknown[]) => mockUpload(...args) }));
jest.mock('./store/atoms', () => ({
  currentRunningState: 'running', currentChatState: 'chat', submitDataState: 'submit', chatIdState: 'id', chatFileState: 'files',
}));
jest.mock('recoil', () => ({
  useRecoilState: (key: string) => [key === 'files' ? mockFiles : 'chat-1', key === 'submit' ? mockSubmit : jest.fn()],
  useRecoilValue: (key: string) => key === 'chat'
    ? { flow: { id: 'a', flow_type: mockFlowType, runtime_driver: 'workstation' } }
    : { error: { code: '' } },
}));
jest.mock('.', () => ({ FLOW_TYPES: { ASSISTANT: 5, WORK_FLOW: 10 } }));
jest.mock('./useWebsocket', () => ({ ActionType: { SKILL_INPUT: 'skill_input', INPUT: 'input' } }));
jest.mock('./appUtils/skillMethod', () => ({ SkillMethod: { getSendParam: () => ({ inputs: {} }) } }));
jest.mock('~/hooks', () => ({ useLocalize: () => (key: string) => key }));
jest.mock('~/hooks/useVoice', () => ({ useVoiceModels: () => ({}) }));
jest.mock('~/components/Voice/SpeechToText', () => () => null);
jest.mock('~/components/Voice/textToSpeechStore', () => ({ useRecordingAudioLoading: () => [false] }));
jest.mock('~/pages/standaloneChat/StandaloneChatContext', () => ({ useOptionalStandaloneChatContext: () => null }));
jest.mock('~/components/Chat/Input/Files/DragDropOverlay', () => () => null);
jest.mock('./components/InputFiles', () => () => null);
jest.mock('./useFileDropAndPaste', () => ({ useFileDropAndPaste: () => ({}) }));

const file = { kind: 'document', name: 'draft.txt', content: 'unique text' };
const suggest = (data: string) => act(() => emitAreaTextEvent({ action: EVENT_TYPE.INPUT_SUBMIT, data }));

it('blocks suggestions during upload, sends the completed draft once and clears the card', async () => {
  let finish!: () => void;
  mockUpload.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve({ data: file }); }));
  render(<ChatInput readOnly={false} v={1} />);
  fireEvent.change(screen.getByLabelText('shared:app_chat.assistantFiles.pick'), {
    target: { files: [new File([file.content], file.name, { type: 'text/plain' })] },
  });
  suggest('First');
  expect(mockSubmit).not.toHaveBeenCalled();
  expect(screen.getByLabelText(/remove draft\.txt/)).toBeInTheDocument();
  await act(async () => finish());
  suggest('Second');
  expect(mockSubmit).toHaveBeenCalledWith(expect.objectContaining({
    input: 'Second', data: { inputs: { assistant_attachments: [file] } },
  }));
  expect(screen.queryByLabelText(/remove draft\.txt/)).not.toBeInTheDocument();
  suggest('Next');
  expect(mockSubmit).toHaveBeenCalledTimes(2);
  expect(mockSubmit).toHaveBeenLastCalledWith(expect.objectContaining({ input: 'Next', data: { inputs: {} } }));
});

it('still sends the attached draft with the composer button', async () => {
  render(<ChatInput readOnly={false} v={1} />);
  act(() => emitAreaTextEvent({ action: EVENT_TYPE.RE_ENTER, text: 'draft', attachments: [file] }));
  await act(async () => { fireEvent.click(screen.getByLabelText('shared:app_chat.send')); });
  expect(mockSubmit).toHaveBeenCalledWith(expect.objectContaining({
    input: 'draft', data: { inputs: { assistant_attachments: [file] } },
  }));
  expect(screen.queryByLabelText(/remove draft\.txt/)).not.toBeInTheDocument();
});

it('retains workflow file inputs when a suggestion is selected', () => {
  mockFlowType = 10;
  mockFiles = [{ name: 'workflow.txt' }];
  render(<ChatInput readOnly={false} v={1} />);
  suggest('Workflow');
  expect(mockSubmit).toHaveBeenCalledWith(expect.objectContaining({
    input: 'Workflow', action: 'input', files: mockFiles,
  }));
});

it('keeps an edited attachment draft separate from an explicit resend', () => {
  render(<ChatInput readOnly={false} v={1} />);
  act(() => emitAreaTextEvent({ action: EVENT_TYPE.RE_ENTER, text: 'draft', attachments: [file] }));
  act(() => emitAreaTextEvent({ action: EVENT_TYPE.RE_ENTER, text: 'old', autoSend: true }));
  expect(mockSubmit).toHaveBeenCalledWith(expect.objectContaining({ input: 'old', data: { inputs: {} } }));
  suggest('New');
  expect(mockSubmit).toHaveBeenLastCalledWith(expect.objectContaining({
    input: 'New', data: { inputs: { assistant_attachments: [file] } },
  }));
});
