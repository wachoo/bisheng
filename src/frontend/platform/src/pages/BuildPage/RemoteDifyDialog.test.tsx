import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { RemoteDifyDialog } from './RemoteDifyDialog';

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  get: vi.fn(),
  update: vi.fn(),
  publish: vi.fn(),
  withdraw: vi.fn(),
  upload: vi.fn(),
}));

vi.mock('@/controllers/API/remoteDify', () => ({
  createRemoteDify: mocks.create,
  getRemoteDify: mocks.get,
  updateRemoteDify: mocks.update,
  publishRemoteDify: mocks.publish,
  withdrawRemoteDify: mocks.withdraw,
}));

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/modals/UploadModal/upload', () => ({ uploadFileWithProgress: mocks.upload }));

const base = {
  id: 'dify-app',
  app_kind: 'remote_dify',
  app_state: 'online',
  name: 'Team app',
  description: '',
  draft_url: 'https://dify.example/chat/draft',
  effective_url: 'https://dify.example/chat/current',
  logo: '/images/current.png',
};

beforeEach(() => vi.resetAllMocks());

it('shows a URL example without filling the field and saves the supplied HTTP address', async () => {
  const user = userEvent.setup();
  render(<RemoteDifyDialog canPublish={false} onClose={vi.fn()} onChange={vi.fn()} />);
  const field = screen.getByLabelText('remoteDify.draftUrl');
  expect(field).toHaveAttribute('placeholder', 'remoteDify.urlExample');
  expect(field).toHaveValue('');

  await user.type(screen.getByLabelText('remoteDify.name'), 'Team app');
  await user.type(field, 'http://dify.example.com/chat/team');
  await user.click(screen.getByRole('button', { name: 'remoteDify.create' }));

  expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({
    webapp_url: 'http://dify.example.com/chat/team',
  }));
});

it('keeps the old address until the saved draft is published directly', async () => {
  const updatedUrl = 'https://dify.example/chat/new';
  const savedDraft = { ...base, draft_url: updatedUrl };
  mocks.get
    .mockResolvedValueOnce({
      ...base,
      publish_status: { release_id: 'old', approval_instance_id: 12, approval_status: 'executed' },
    })
    .mockResolvedValueOnce(savedDraft)
    .mockResolvedValue({ ...savedDraft, effective_url: updatedUrl, current_release_id: 'new' });
  mocks.publish.mockResolvedValue({ app_state: 'online', current_release_id: 'new', staged_release_id: null });
  const user = userEvent.setup();
  render(<RemoteDifyDialog appId="dify-app" canPublish onClose={vi.fn()} onChange={vi.fn()} />);
  const field = await screen.findByLabelText('remoteDify.draftUrl');
  const publishButton = screen.getByRole('button', { name: 'remoteDify.publish' });
  await user.clear(field);
  expect(screen.queryByText('remoteDify.approvalTitle')).not.toBeInTheDocument();
  await user.type(field, updatedUrl);
  expect(publishButton).toBeDisabled();
  await user.click(screen.getByRole('button', { name: 'remoteDify.save' }));
  await waitFor(() => expect(publishButton).toBeEnabled());
  expect(mocks.update).toHaveBeenCalledWith('dify-app', {
    name: 'Team app',
    description: '',
    logo: '/images/current.png',
    webapp_url: updatedUrl,
  });
  expect(screen.getByText(base.effective_url)).toBeInTheDocument();
  await user.click(publishButton);
  expect(mocks.publish).toHaveBeenCalledWith('dify-app');
  expect(await screen.findByText(updatedUrl)).toBeInTheDocument();
  expect(screen.queryByText(base.effective_url)).not.toBeInTheDocument();
});

it('withdraws the specific in-flight approval instance', async () => {
  mocks.get.mockResolvedValueOnce({
    ...base,
    publish_status: { release_id: 'release', approval_instance_id: 123, approval_status: 'pending', is_applicant: true },
  }).mockResolvedValue(base);
  const user = userEvent.setup();
  render(<RemoteDifyDialog appId="dify-app" canPublish onClose={vi.fn()} onChange={vi.fn()} />);
  const withdrawButton = await screen.findByRole('button', { name: 'remoteDify.withdraw' });
  expect(screen.queryByRole('button', { name: 'remoteDify.publish' })).not.toBeInTheDocument();
  await user.click(withdrawButton);
  await waitFor(() => expect(mocks.withdraw).toHaveBeenCalledWith('dify-app', 123));
});

it('saves the uploaded icon path and clears it explicitly', async () => {
  const storedLogo = '/images/updated.png';
  mocks.get.mockResolvedValueOnce(base).mockResolvedValue({ ...base, logo: storedLogo });
  mocks.upload.mockResolvedValue({ relative_path: storedLogo, file_path: '/downloads/updated.png' });
  const user = userEvent.setup();
  render(<RemoteDifyDialog appId="dify-app" canPublish onClose={vi.fn()} onChange={vi.fn()} />);
  const upload = await screen.findByLabelText('remoteDify.uploadLogo');
  await user.upload(upload, new File(['png'], 'updated.png', { type: 'image/png' }));
  const saveButton = screen.getByRole('button', { name: 'remoteDify.save' });
  await waitFor(() => expect(saveButton).toBeEnabled());
  await user.click(saveButton);
  await waitFor(() => expect(mocks.update).toHaveBeenLastCalledWith('dify-app', expect.objectContaining({ logo: storedLogo })));
  await waitFor(() => expect(saveButton).toBeDisabled());
  mocks.get.mockResolvedValue({ ...base, logo: null });
  await user.click(screen.getByRole('button', { name: 'remoteDify.removeLogo' }));
  await user.click(saveButton);
  await waitFor(() => expect(mocks.update).toHaveBeenLastCalledWith('dify-app', expect.objectContaining({ logo: null })));
});
