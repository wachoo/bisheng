import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ComponentProps } from 'react';
import ECharts from './Echarts';
import { loadScript } from './Mermaid';

jest.mock('./Mermaid', () => ({ loadScript: jest.fn() }));
jest.mock('~/hooks', () => ({
  useLocalize: () => (key: string) => key,
  useScrollRevealRef: () => undefined,
}));
jest.mock('~/utils', () => ({ copyText: jest.fn() }));
jest.mock('~/components/ui', () => ({
  Button: ({ children, onClick }: ComponentProps<'button'>) => (
    <button onClick={onClick}>{children}</button>
  ),
}));

const setOption = jest.fn();
const tree = {
  type: 'tree',
  orient: 'vertical',
  label: { position: 'top', fontSize: 11 },
  data: [{ name: 'Root\nLevel 1', children: [{ name: 'Branch', children: [{ name: 'Leaf' }] }] }],
};
const title = { text: 'Procurement policies', left: 'center' };

beforeEach(() => {
  jest.mocked(loadScript).mockResolvedValue({
    init: () => ({ setOption, resize: jest.fn(), dispose: jest.fn() }),
  });
});

test('renders a saved tree without entry animation and leaves room for its title', async () => {
  const savedOption = { title, series: [tree] };
  render(<ECharts option={JSON.stringify(savedOption)} />);

  await waitFor(() => expect(setOption).toHaveBeenCalledWith({
    title,
    series: [{ ...tree, top: 80, animation: false }],
  }));

  fireEvent.click(screen.getByRole('button', { name: 'com_ui_code' }));
  expect(JSON.parse(screen.getByText(/Procurement policies/).textContent ?? '')).toEqual(savedOption);
});

test('preserves explicit tree settings and other series in the same chart', async () => {
  const bar = { type: 'bar', data: [2, 3] };
  const customTree = { ...tree, top: '18%', animationDuration: 300 };
  const savedOption = { title, series: [customTree, bar] };
  render(<ECharts option={JSON.stringify(savedOption)} />);

  await waitFor(() => expect(setOption).toHaveBeenCalledWith(savedOption));
});

test('uses animation defaults for object-form trees without adding a title margin', async () => {
  const savedOption = { series: tree };
  render(<ECharts option={JSON.stringify(savedOption)} />);

  await waitFor(() => expect(setOption).toHaveBeenCalledWith({
    series: { ...tree, animation: false },
  }));
});

test('keeps the default tree bounds when the title is positioned in the middle', async () => {
  const savedOption = { title: { ...title, top: 'middle' }, series: [tree] };
  render(<ECharts option={JSON.stringify(savedOption)} />);

  await waitFor(() => expect(setOption).toHaveBeenCalledWith({
    ...savedOption,
    series: [{ ...tree, animation: false }],
  }));
});
