import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentReviewPanel from '../AgentReviewPanel';
import {
  acceptProposal,
  EntryPreview,
  getLinkChecks,
  LinkCheck,
  previewEntry,
  ProposalItem,
  ProposedData,
  rejectProposal,
  updateLink,
} from '@/services/api';

jest.mock('@/services/api', () => ({
  getLinkChecks: jest.fn(),
  updateLink: jest.fn(),
  previewEntry: jest.fn(),
  acceptProposal: jest.fn(),
  rejectProposal: jest.fn(),
  bulkApproveVerified: jest.fn(),
}));

const mockChecks = getLinkChecks as jest.Mock;
const mockUpdateLink = updateLink as jest.Mock;
const mockPreview = previewEntry as jest.Mock;
const mockAccept = acceptProposal as jest.Mock;

const proposal = (model: string, extra: Partial<ProposalItem> = {}): ProposalItem => ({
  type: 'new_scent',
  field: 'soap',
  brand: 'Stirling',
  model,
  suggested_pattern: 'x',
  evidence: [],
  source_url: `https://store.example/${model.toLowerCase()}`,
  confidence: 0.9,
  comment_id: 'a',
  ...extra,
});

const check = (status: LinkCheck['status'], extra: Partial<LinkCheck> = {}): LinkCheck => ({
  status,
  title: '',
  image_url: '',
  detail: '',
  listed_title: '',
  listed_url: '',
  listed_last_seen: '',
  ...extra,
});

const data = (proposals: ProposalItem[], month = '2026-12'): ProposedData => ({
  metadata: { month, processed_at: '2026-12-26T10:00:00', proposal_count: proposals.length },
  proposals,
});

const panel = (proposedData: ProposedData | null, props = {}) => (
  <AgentReviewPanel
    verifiedData={null}
    proposedData={proposedData}
    loading={false}
    month='2026-12'
    field='soap'
    onDataRefresh={jest.fn()}
    {...props}
  />
);

const card = (model: string) => within(screen.getByRole('article', { name: `Stirling ${model}` }));

describe('AgentReviewPanel proposals', () => {
  beforeEach(() => {
    mockChecks.mockResolvedValue({});
    mockUpdateLink.mockResolvedValue({ success: true, message: '' });
  });

  test('opens on the proposals when there are no verifications', async () => {
    render(panel(data([proposal('Yue')])));
    expect(await screen.findByRole('article', { name: 'Stirling Yue' })).toBeInTheDocument();
  });

  test('shows the page title and photo of a working link', async () => {
    mockChecks.mockResolvedValue({
      0: check('found', { title: 'Yue - Shave Soap', image_url: 'https://cdn.example/yue.jpg' }),
    });
    render(panel(data([proposal('Yue')])));
    expect(await screen.findByText('Yue - Shave Soap')).toBeInTheDocument();
    expect(card('Yue').getByText('page confirms it')).toBeInTheDocument();
    const photo = card('Yue').getByRole('img');
    expect(photo).toHaveAttribute('src', 'https://cdn.example/yue.jpg');
    expect(photo).toHaveAttribute('referrerpolicy', 'no-referrer');
  });

  test('a store listing confirms a soap whose link is dead', async () => {
    mockChecks.mockResolvedValue({
      0: check('gone', {
        listed_title: 'Stirling Eggnog Soap',
        listed_url: 'https://shop.example/products/eggnog',
        listed_last_seen: '2026-12-30T01:00:00+00:00',
      }),
    });
    render(panel(data([proposal('Eggnog')])));
    expect(await screen.findByText('listed by a store')).toBeInTheDocument();
    expect(card('Eggnog').getByRole('link', { name: 'Stirling Eggnog Soap' })).toHaveAttribute(
      'href',
      'https://shop.example/products/eggnog'
    );
    expect(card('Eggnog').queryByText('dead link')).not.toBeInTheDocument();
  });

  test('lists confirmed soaps first and counts both groups', async () => {
    mockChecks.mockResolvedValue({ 0: check('gone'), 1: check('found') });
    render(panel(data([proposal('Dead'), proposal('Yue')])));
    expect(await screen.findByText('dead link')).toBeInTheDocument();
    const names = screen.getAllByRole('article').map(a => a.getAttribute('aria-label'));
    expect(names).toEqual(['Stirling Yue', 'Stirling Dead']);
    expect(screen.getByText('1 confirmed, 1 to look at')).toBeInTheDocument();
  });

  test('hides soaps already in the catalog', async () => {
    render(panel(data([proposal('Yue', { _in_catalog: true }), proposal('Mellon')])));
    await screen.findByText('0 confirmed, 1 to look at');
    expect(screen.getByRole('article', { name: 'Stirling Mellon' })).toBeInTheDocument();
    expect(screen.queryByRole('article', { name: 'Stirling Yue' })).not.toBeInTheDocument();
  });

  test('a replaced link is saved and checked again', async () => {
    mockChecks.mockResolvedValueOnce({ 0: check('gone') });
    mockChecks.mockResolvedValueOnce({ 0: check('found', { title: 'Better page' }) });
    const onDataRefresh = jest.fn();
    render(panel(data([proposal('Yue')]), { onDataRefresh }));
    await screen.findByText('dead link');
    await userEvent.click(screen.getByRole('button', { name: 'Replace link' }));
    await userEvent.type(screen.getByLabelText('New link'), 'https://new.example/yue');
    await userEvent.click(screen.getByRole('button', { name: 'Save link' }));
    expect(mockUpdateLink).toHaveBeenCalledWith('2026-12', 0, 'https://new.example/yue');
    expect(await screen.findByText('Better page')).toBeInTheDocument();
    expect(onDataRefresh).toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: 'Replace link' })).toBeInTheDocument();
  });

  test('says so when the links could not be checked', async () => {
    mockChecks.mockRejectedValue(new Error('down'));
    render(panel(data([proposal('Yue')])));
    expect(await screen.findByText(/could not be checked/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Accept' })).toBeEnabled();
  });

  test('stays in place while the same month reloads, but not for another month', async () => {
    const { rerender } = render(panel(data([proposal('Yue')])));
    await screen.findByText('0 confirmed, 1 to look at');
    expect(mockChecks).toHaveBeenCalledTimes(1);
    rerender(panel(data([proposal('Yue')]), { loading: true }));
    expect(screen.getByRole('article', { name: 'Stirling Yue' })).toBeInTheDocument();
    expect(mockChecks).toHaveBeenCalledTimes(1);
    rerender(panel(data([proposal('Yue')]), { loading: true, month: '2026-11' }));
    expect(screen.queryByRole('article')).not.toBeInTheDocument();
  });
});

describe('editing a soap', () => {
  const preview = (extra: Partial<EntryPreview> = {}): EntryPreview => ({
    entry: '    Yue (Moon):\n      patterns:\n      - stirling.*yue',
    new_brand: false,
    in_catalog: false,
    own_post: { text: 'Stirling - Yue', matches: true },
    posts: [],
    confirmed_others: [],
    confirmed_others_total: 0,
    ...extra,
  });
  const retype = async (label: string, text: string) => {
    const input = card('Yue').getByLabelText(label);
    await userEvent.clear(input);
    await userEvent.type(input, text);
  };

  beforeEach(() => {
    jest.clearAllMocks();
    mockChecks.mockResolvedValue({});
    mockPreview.mockResolvedValue(preview());
    mockAccept.mockResolvedValue({ success: true, message: 'Added Stirling - Yue (Moon)' });
  });

  test('accepts the edited name and patterns, and says what was added', async () => {
    render(panel(data([proposal('Yue')])));
    await retype('Scent', 'Yue (Moon)');
    await retype('Pattern 1', 'stirling.*yue');
    await userEvent.click(card('Yue').getByRole('button', { name: 'Add pattern' }));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Add pattern' }));
    await userEvent.type(card('Yue').getByLabelText('Pattern 3'), 'stirling.*moon');
    await userEvent.selectOptions(card('Yue').getByLabelText('Format'), 'Cream');
    await userEvent.click(card('Yue').getByRole('button', { name: 'Accept' }));
    expect(mockAccept).toHaveBeenCalledWith('2026-12', 0, {
      brand: 'Stirling',
      model: 'Yue (Moon)',
      patterns: ['stirling.*yue', 'stirling.*moon'],
      format: 'Cream',
    });
    expect(await screen.findByRole('status')).toHaveTextContent('Added Stirling - Yue (Moon)');
  });

  test('keeps an accepted soap in place, so that the next one does not move up', async () => {
    const soaps = [proposal('Yue'), proposal('Eggnog')];
    const { rerender } = render(panel(data(soaps)));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Accept' }));
    rerender(panel(data([{ ...soaps[0], _status: 'accepted' }, soaps[1]])));
    const names = screen.getAllByRole('article').map(a => a.getAttribute('aria-label'));
    expect(names).toEqual(['Stirling Yue', 'Stirling Eggnog']);
    expect(card('Yue').getByRole('status')).toHaveTextContent('Added Stirling - Yue (Moon)');
    expect(card('Yue').queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument();
  });

  test('removes the chosen pattern, but never the only one', async () => {
    render(panel(data([proposal('Yue', { patterns: ['one', 'two', 'three'] })])));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Remove pattern 2' }));
    expect(card('Yue').getByLabelText('Pattern 2')).toHaveValue('three');
    await userEvent.click(card('Yue').getByRole('button', { name: 'Remove pattern 1' }));
    expect(card('Yue').getByLabelText('Pattern 1')).toHaveValue('three');
    expect(card('Yue').queryByRole('button', { name: /Remove pattern/ })).not.toBeInTheDocument();
  });

  test('needs at least one pattern to test or accept', async () => {
    render(panel(data([proposal('Yue')])));
    await userEvent.clear(card('Yue').getByLabelText('Pattern 1'));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Add pattern' }));
    await userEvent.type(card('Yue').getByLabelText('Pattern 2'), ' ');
    expect(card('Yue').getByText('Enter at least one pattern.')).toBeInTheDocument();
    expect(card('Yue').getByRole('button', { name: 'Accept' })).toBeDisabled();
    expect(card('Yue').getByRole('button', { name: 'Test' })).toBeDisabled();
    await userEvent.type(card('Yue').getByLabelText('Pattern 2'), 'yue');
    expect(card('Yue').queryByText('Enter at least one pattern.')).not.toBeInTheDocument();
    expect(card('Yue').getByRole('button', { name: 'Accept' })).toBeEnabled();
  });

  test('tests an edit and shows the entry and the posts', async () => {
    mockPreview.mockResolvedValue(
      preview({
        own_post: { text: 'Stirling - Yue', matches: false },
        posts: [
          { text: 'yue soap', count: 2, before: '', after: 'Stirling - Yue', result: 'matches' },
        ],
        confirmed_others: [{ text: 'moon yue', soap: 'Zingari - Moon' }],
        confirmed_others_total: 1,
      })
    );
    render(panel(data([proposal('Yue')])));
    await retype('Pattern 1', 'yue');
    await userEvent.click(card('Yue').getByRole('button', { name: 'Test' }));
    expect(await screen.findByText(/Yue \(Moon\):/)).toBeInTheDocument();
    expect(mockPreview.mock.calls[0][2].patterns).toEqual(['yue']);
    expect(card('Yue').getByText(/Does not match the post it came from/)).toBeInTheDocument();
    expect(card('Yue').getByText(/×2: unmatched → Stirling - Yue/)).toBeInTheDocument();
    expect(card('Yue').getByText(/also fits 1 confirmed entry/)).toBeInTheDocument();
  });

  test('hides a test result once the entry changes', async () => {
    render(panel(data([proposal('Yue')])));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Test' }));
    await screen.findByText(/Matches the post it came from/);
    await retype('Scent', 'Yu');
    expect(screen.queryByText(/Matches the post it came from/)).not.toBeInTheDocument();
    expect(card('Yue').getByText('Changed since the last test.')).toBeInTheDocument();
  });

  test("shows the server's reason when a pattern is wrong", async () => {
    mockPreview.mockRejectedValue({ response: { data: { detail: "'x((' is not valid" } } });
    render(panel(data([proposal('Yue')])));
    await userEvent.click(card('Yue').getByRole('button', { name: 'Test' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("'x((' is not valid");
  });

  test('forgets edits when another month is shown', async () => {
    const { rerender } = render(panel(data([proposal('Yue')])));
    await retype('Scent', 'Wrong');
    rerender(panel(data([proposal('Yue')], '2026-11'), { month: '2026-11' }));
    expect(card('Yue').getByLabelText('Scent')).toHaveValue('Yue');
    await screen.findByText(/to look at/);
  });
});

describe('catalog problems', () => {
  const warning = "The catalog says 'Rofaza', but the tin says 'Rozafa'. Rename the scent.";
  const problem = proposal('Rofaza', {
    type: 'catalog_problem',
    suggested_pattern: undefined,
    warning,
  });

  beforeEach(() => {
    jest.clearAllMocks();
    mockChecks.mockResolvedValue({ 0: check('found') });
  });

  test('come first, in full, and can only be dismissed', async () => {
    render(panel(data([proposal('Yue'), problem])));
    expect(await screen.findByText('1 catalog problem to fix')).toBeInTheDocument();
    const names = screen.getAllByRole('article').map(a => a.getAttribute('aria-label'));
    expect(names).toEqual(['Stirling Rofaza', 'Stirling Yue']);
    expect(card('Rofaza').getByText(warning)).toBeInTheDocument();
    const buttons = card('Rofaza').getAllByRole('button');
    expect(buttons.map(b => b.textContent)).toEqual(['Dismiss']);
    expect(await screen.findByText('1 confirmed, 0 to look at')).toBeInTheDocument();
    await userEvent.click(buttons[0]);
    expect(rejectProposal).toHaveBeenCalledWith('2026-12', 1, undefined);
    expect(await card('Rofaza').findByRole('status')).toHaveTextContent('Dismissed');
  });
});
