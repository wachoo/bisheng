import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { RemoteDifyDialog } from './RemoteDifyDialog';

const mocks = vi.hoisted(() => ({
  preview: vi.fn(),
  create: vi.fn(),
  get: vi.fn(),
  update: vi.fn(),
  publish: vi.fn(),
  withdraw: vi.fn(),
  upload: vi.fn(),
  user: { user_id: 1, tenant_id: 1, role: 'admin', is_global_super: false },
  department: vi.fn(),
  saveDepartment: vi.fn(),
}));

vi.mock('@/controllers/API/remoteDify', () => ({
  previewRemoteLink: mocks.preview,
  createRemoteDify: mocks.create,
  getRemoteDify: mocks.get,
  updateRemoteDify: mocks.update,
  publishRemoteDify: mocks.publish,
  withdrawRemoteDify: mocks.withdraw,
}));

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/AssetHealth', () => ({ AssetHealth: ({ assetKey }: { assetKey: string }) => <span>{assetKey}</span> }));
vi.mock('@/modals/UploadModal/upload', () => ({ uploadFileWithProgress: mocks.upload }));
vi.mock('@/contexts/userContext', async () => {
  const { createContext } = await import('react');
  return { userContext: createContext({ user: mocks.user }) };
});
vi.mock('@/controllers/API/companyBoards', () => ({
  getAssetDepartment: mocks.department,
  saveAssetDepartment: mocks.saveDepartment,
}));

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

beforeEach(() => {
  vi.resetAllMocks();
  mocks.preview.mockResolvedValue({ open_mode: 'embed' });
  mocks.user.is_global_super = false;
});

it('previews external redirects and flags studio management links', async () => {
  mocks.preview.mockResolvedValue({ open_mode: 'redirect' });
  const user = userEvent.setup();
  render(<RemoteDifyDialog canPublish={false} onClose={vi.fn()} onChange={vi.fn()} />);
  const field = screen.getByLabelText('remoteDify.draftUrl');
  await user.click(field);
  await user.paste('https://example.com/#/docs');
  expect(await screen.findByText('remoteDify.preview.redirect')).toBeInTheDocument();
  await user.clear(field);
  await user.paste('https://dify.example/app/123/configuration');
  expect(await screen.findByText('remoteDify.preview.studio')).toBeInTheDocument();
  expect(screen.queryByText('remoteDify.preview.redirect')).toBeNull();
});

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
  expect(screen.getByText('app:dify-app')).toBeInTheDocument();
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

it('finds a nested department by search and saves it without submitting the Dify draft', async () => {
  mocks.get.mockResolvedValue(base);
  mocks.user.is_global_super = true;
  mocks.department.mockResolvedValue({
    item: { id: 'app:dify-app', kind: 'employee', name: base.name, department_id: null, override_department_id: null, revision: 3 },
    departments: [
      { id: 2, name: 'Operations', parent_id: null },
      { id: 7, name: 'Operations / Supply Planning', parent_id: 2 },
      { id: 8, name: 'Operations / Vendor Management', parent_id: 2 },
    ],
  });
  mocks.saveDepartment.mockResolvedValue({ revision: 4, override_department_id: 7 });
  const user = userEvent.setup();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}>
    <RemoteDifyDialog appId="dify-app" canPublish onClose={vi.fn()} onChange={vi.fn()} />
  </QueryClientProvider>);
  await user.clear(await screen.findByLabelText('remoteDify.name'));
  await user.type(screen.getByLabelText('remoteDify.name'), 'A changed Dify draft');
  await user.click(await screen.findByRole('button', { name: 'assetDepartments.editAsset' }));
  expect(await screen.findByRole('button', { name: 'Operations' })).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Supply Planning' })).not.toBeInTheDocument();
  const departmentSearch = screen.getByPlaceholderText('bs:department.search');
  await waitFor(() => expect(departmentSearch).toHaveFocus());
  await user.keyboard('supply pla');
  await user.keyboard('{Enter}');
  expect(mocks.update).not.toHaveBeenCalled();
  expect(mocks.saveDepartment).not.toHaveBeenCalled();
  const matchingDepartment = await screen.findByRole('button', { name: 'Supply Planning' });
  const parentBranch = screen.getByRole('button', { name: 'Operations' }).closest('li')!;
  expect(within(parentBranch).getByRole('button', { name: 'Supply Planning' })).toBe(matchingDepartment);
  expect(screen.queryByRole('button', { name: 'Vendor Management' })).not.toBeInTheDocument();
  await user.click(matchingDepartment);
  await user.click(screen.getByRole('button', { name: 'assetDepartments.save' }));
  await waitFor(() => expect(mocks.saveDepartment).toHaveBeenCalledWith('app:dify-app', 7, 3, null));
  expect(mocks.update).not.toHaveBeenCalled();
  expect(mocks.publish).not.toHaveBeenCalled();
  expect(screen.getByLabelText('remoteDify.name')).toHaveValue('A changed Dify draft');
});
