import { useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { EditedSoap, EntryPreview, PreviewPost, ProposalItem, previewEntry } from '@/services/api';
import { errorDetail } from '@/utils/errorDetail';

/** The entry as typed; blank patterns are left out when it is sent. */
export interface SoapDraft {
  brand: string;
  model: string;
  patterns: string[];
  format: string;
}

export const draftOf = (proposal: ProposalItem): SoapDraft => ({
  brand: proposal.brand,
  model: proposal.model,
  patterns: proposal.patterns ?? [proposal.suggested_pattern ?? ''],
  format: proposal.format ?? '',
});

export const editedSoap = (draft: SoapDraft): EditedSoap => ({
  ...draft,
  patterns: draft.patterns.filter(pattern => pattern.trim()),
});

export const hasPattern = (draft: SoapDraft) => draft.patterns.some(pattern => pattern.trim());

interface SoapEntryEditorProps {
  month: string;
  index: number;
  isNewScent: boolean;
  draft: SoapDraft;
  onChange: (draft: SoapDraft) => void;
}

export function SoapEntryEditor({
  month,
  index,
  isNewScent,
  draft,
  onChange,
}: SoapEntryEditorProps) {
  const [tested, setTested] = useState<{ draft: SoapDraft; preview: EntryPreview } | null>(null);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const change = (values: Partial<SoapDraft>) => {
    setError(null);
    onChange({ ...draft, ...values });
  };

  const test = async () => {
    setTesting(true);
    setError(null);
    try {
      setTested({ draft, preview: await previewEntry(month, index, editedSoap(draft)) });
    } catch (err) {
      setTested(null);
      setError(errorDetail(err, 'The entry could not be tested'));
    } finally {
      setTesting(false);
    }
  };

  const label = 'text-gray-500 text-xs block mb-1';
  return (
    <div className='md:col-span-2 space-y-3'>
      <div className='grid grid-cols-1 md:grid-cols-[1fr_1fr_8rem] gap-3'>
        <label>
          <span className={label}>Brand</span>
          <Input
            value={draft.brand}
            onChange={e => change({ brand: e.target.value })}
            className='h-8 text-sm'
          />
        </label>
        <label>
          <span className={label}>Scent</span>
          <Input
            value={draft.model}
            onChange={e => change({ model: e.target.value })}
            className='h-8 text-sm'
          />
        </label>
        {isNewScent && (
          <label>
            <span className={label}>Format</span>
            <select
              value={draft.format}
              onChange={e => change({ format: e.target.value })}
              className='h-8 w-full rounded-md border border-input bg-white px-2 text-sm'
            >
              <option value=''>Soap (default)</option>
              <option value='Cream'>Cream</option>
              <option value='Foam'>Foam</option>
              <option value='Gel'>Gel</option>
            </select>
          </label>
        )}
      </div>
      <fieldset>
        <legend className={label}>Patterns</legend>
        <div className='space-y-2'>
          {draft.patterns.map((pattern, i) => (
            <div key={i} className='flex items-center gap-2'>
              <Input
                aria-label={`Pattern ${i + 1}`}
                aria-invalid={!hasPattern(draft)}
                value={pattern}
                onChange={e =>
                  change({ patterns: draft.patterns.map((p, j) => (j === i ? e.target.value : p)) })
                }
                autoFocus={i > 0 && pattern === ''}
                spellCheck={false}
                className='h-8 text-xs font-mono'
              />
              {draft.patterns.length > 1 && (
                <Button
                  size='sm'
                  variant='ghost'
                  aria-label={`Remove pattern ${i + 1}`}
                  onClick={() => change({ patterns: draft.patterns.filter((_, j) => j !== i) })}
                >
                  ✕
                </Button>
              )}
            </div>
          ))}
        </div>
        {!hasPattern(draft) && (
          <p className='mt-1 text-xs text-red-600'>Enter at least one pattern.</p>
        )}
        <Button
          size='sm'
          variant='outline'
          className='mt-2'
          onClick={() => change({ patterns: [...draft.patterns, ''] })}
        >
          Add pattern
        </Button>
      </fieldset>
      <Button size='sm' variant='outline' onClick={test} disabled={testing || !hasPattern(draft)}>
        {testing ? 'Testing...' : 'Test'}
      </Button>
      {error && (
        <p role='alert' className='text-sm text-red-600'>
          {error}
        </p>
      )}
      {tested &&
        (tested.draft === draft ? (
          <TestResult preview={tested.preview} month={month} />
        ) : (
          <p className='text-xs text-gray-500'>Changed since the last test.</p>
        ))}
    </div>
  );
}

function TestResult({ preview, month }: { preview: EntryPreview; month: string }) {
  if (preview.in_catalog) {
    return (
      <p className='text-sm text-amber-700'>
        This soap is already in the catalog. Accepting it adds nothing.
      </p>
    );
  }
  const own = preview.own_post;
  const posts = (result: PreviewPost['result']) => preview.posts.filter(p => p.result === result);
  const others = preview.confirmed_others;
  return (
    <div className='space-y-2 rounded border bg-gray-50 p-3 text-xs'>
      <p className='text-gray-500'>
        Accept adds this to soaps.yaml{' '}
        {preview.new_brand && <Badge variant='outline'>new brand</Badge>}
      </p>
      <pre className='overflow-x-auto rounded border bg-white p-2 font-mono'>{preview.entry}</pre>
      {own && (
        <p className={own.matches ? 'text-green-700' : 'font-medium text-red-700'}>
          {own.matches
            ? 'Matches the post it came from: '
            : 'Does not match the post it came from: '}
          <code>{own.text}</code>
        </p>
      )}
      <PostList title={`Posts in ${month} that become this soap`} posts={posts('matches')} />
      <PostList
        title='Also fits these posts, but another soap wins'
        posts={posts('kept')}
        className='text-amber-700'
      />
      <PostList title='Other posts that change' posts={posts('changed')} className='text-red-700' />
      {others.length > 0 && (
        <div className='text-amber-700'>
          Maybe too broad: it also fits {preview.confirmed_others_total} confirmed{' '}
          {preview.confirmed_others_total === 1 ? 'entry' : 'entries'} of other soaps
          <ul className='mt-1 list-disc pl-5'>
            {others.map(o => (
              <li key={`${o.soap}|${o.text}`}>
                <code>{o.text}</code> ({o.soap})
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function PostList({
  title,
  posts,
  className = 'text-gray-700',
}: {
  title: string;
  posts: PreviewPost[];
  className?: string;
}) {
  if (posts.length === 0) return null;
  return (
    <div className={className}>
      {title}
      <ul className='mt-1 list-disc pl-5'>
        {posts.map(p => (
          <li key={p.text}>
            <code>{p.text}</code>
            {p.count > 1 && ` ×${p.count}`}: {p.before || 'unmatched'}
            {p.before !== p.after && ` → ${p.after || 'unmatched'}`}
          </li>
        ))}
      </ul>
    </div>
  );
}
