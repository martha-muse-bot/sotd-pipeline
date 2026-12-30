'use client';

import React, { useState, useMemo, useCallback, useEffect, useRef } from 'react';
import {
  ColumnDef,
  SortingState,
  getCoreRowModel,
  getSortedRowModel,
  getPaginationRowModel,
  useReactTable,
  flexRender,
} from '@tanstack/react-table';

import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  VerifiedData,
  ProposedData,
  VerificationItem,
  ProposalItem,
  LinkCheck,
  getLinkChecks,
  updateLink,
  bulkApproveVerified,
  acceptProposal,
  rejectProposal,
  EditedSoap,
} from '@/services/api';
import { errorDetail } from '@/utils/errorDetail';
import { SoapEntryEditor, draftOf, editedSoap, hasPattern } from './SoapEntryEditor';

// --- Props ---

interface AgentReviewPanelProps {
  verifiedData: VerifiedData | null;
  proposedData: ProposedData | null;
  loading: boolean;
  month: string;
  field: string;
  onDataRefresh: () => void;
}

// --- Verdict Badge ---

function VerdictBadge({ verdict }: { verdict: VerificationItem['verdict'] }) {
  switch (verdict) {
    case 'verified':
      return <Badge className='bg-green-100 text-green-800 border-green-300'>verified</Badge>;
    case 'needs_review':
      return <Badge className='bg-amber-100 text-amber-800 border-amber-300'>needs review</Badge>;
    case 'incorrect':
      return <Badge className='bg-red-100 text-red-800 border-red-300'>incorrect</Badge>;
    default:
      return <Badge variant='outline'>{verdict}</Badge>;
  }
}

// --- Proposal Type Badge ---

function ProposalTypeBadge({ type }: { type: ProposalItem['type'] }) {
  switch (type) {
    case 'new_scent':
      return <Badge className='bg-blue-100 text-blue-800 border-blue-300'>new scent</Badge>;
    case 'new_pattern':
      return <Badge className='bg-purple-100 text-purple-800 border-purple-300'>new pattern</Badge>;
    case 'new_product':
      return <Badge className='bg-green-100 text-green-800 border-green-300'>new product</Badge>;
    case 'catalog_problem':
      return <Badge className='bg-red-100 text-red-800 border-red-300'>catalog problem</Badge>;
    default:
      return <Badge variant='outline'>{type}</Badge>;
  }
}

// --- Proposal Status Badge ---

function ProposalStatusBadge({ item }: { item: ProposalItem }) {
  if (item._status === 'accepted') {
    return <Badge className='bg-green-100 text-green-800 border-green-300'>accepted</Badge>;
  }
  if (item._status === 'rejected') {
    return <Badge className='bg-red-100 text-red-800 border-red-300'>rejected</Badge>;
  }
  return <Badge className='bg-gray-100 text-gray-800 border-gray-300'>pending</Badge>;
}

// --- Link Check ---

const isConfirmed = (check?: LinkCheck) => check?.status === 'found' || !!check?.listed_url;

const isProblem = (proposal: ProposalItem) => proposal.type === 'catalog_problem';

const isOpen = (proposal: ProposalItem) => !proposal._status && !proposal._in_catalog;

const LINK_LABELS: Record<LinkCheck['status'], [string, string]> = {
  found: ['page confirms it', 'bg-green-100 text-green-800 border-green-300'],
  wsdb: ['WSDB only', 'bg-amber-100 text-amber-800 border-amber-300'],
  mentioned: [
    'named on the page, not in its title',
    'bg-amber-100 text-amber-800 border-amber-300',
  ],
  not_mentioned: ['page does not name it', 'bg-red-100 text-red-800 border-red-300'],
  gone: ['dead link', 'bg-red-100 text-red-800 border-red-300'],
  unknown: ["couldn't check", 'bg-gray-100 text-gray-800 border-gray-300'],
  no_link: ['no link', 'bg-gray-100 text-gray-800 border-gray-300'],
};

function LinkBadge({ check }: { check: LinkCheck }) {
  const [label, className] = check.listed_url
    ? ['listed by a store', LINK_LABELS.found[1]]
    : LINK_LABELS[check.status];
  return (
    <Badge className={className} title={check.detail || undefined}>
      {label}
    </Badge>
  );
}

function Photo({ url, alt }: { url: string; alt: string }) {
  const [failed, setFailed] = useState(false);
  if (!url || failed) {
    return (
      <div className='w-40 h-40 shrink-0 rounded border bg-gray-50 text-gray-400 text-xs flex items-center justify-center'>
        No photo
      </div>
    );
  }
  return (
    <a href={url} target='_blank' rel='noopener noreferrer' className='shrink-0'>
      <img
        src={url}
        alt={alt}
        loading='lazy'
        referrerPolicy='no-referrer'
        onError={() => setFailed(true)}
        className='w-40 h-40 rounded border object-contain bg-white'
      />
    </a>
  );
}

function ReplaceLink({ onSave }: { onSave: (url: string) => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [url, setUrl] = useState('');
  const [saving, setSaving] = useState(false);

  if (!editing) {
    return (
      <Button size='sm' variant='outline' onClick={() => setEditing(true)}>
        Replace link
      </Button>
    );
  }
  const save = async () => {
    setSaving(true);
    try {
      await onSave(url.trim());
      setEditing(false);
      setUrl('');
    } catch {
      // The table shows the error; keep what was typed
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className='flex items-center gap-2'>
      <Input
        aria-label='New link'
        placeholder='https://'
        value={url}
        onChange={e => setUrl(e.target.value)}
        className='w-72 h-8 text-sm'
      />
      <Button size='sm' onClick={save} disabled={saving || !url.trim()}>
        {saving ? 'Checking...' : 'Save link'}
      </Button>
      <Button size='sm' variant='ghost' onClick={() => setEditing(false)}>
        Cancel
      </Button>
    </div>
  );
}

// --- Expandable Text ---

function ExpandableText({ text, maxLength = 80 }: { text: string; maxLength?: number }) {
  const [expanded, setExpanded] = useState(false);
  if (text.length <= maxLength) return <span>{text}</span>;
  return (
    <span>
      {expanded ? text : text.slice(0, maxLength) + '...'}
      <button
        onClick={() => setExpanded(!expanded)}
        className='ml-1 text-blue-600 hover:text-blue-800 text-xs'
      >
        {expanded ? 'less' : 'more'}
      </button>
    </span>
  );
}

// --- Matched Display Helper ---

function formatMatched(matched: Record<string, unknown>): string {
  const brand = (matched.brand as string) || '';
  const model = (matched.model as string) || (matched.scent as string) || '';
  if (brand && model) return `${brand} ${model}`;
  if (brand) return brand;
  if (model) return model;
  return JSON.stringify(matched);
}

// ==========================================
// Verifications Tab
// ==========================================

interface VerificationsTableProps {
  verifications: VerificationItem[];
  field: string;
  month: string;
  onDataRefresh: () => void;
}

function VerificationsTable({
  verifications,
  field,
  month: _month,
  onDataRefresh,
}: VerificationsTableProps) {
  const [sorting, setSorting] = useState<SortingState>([{ id: 'confidence', desc: false }]);
  const [verdictFilter, setVerdictFilter] = useState<string>('all');
  const [rowSelection, setRowSelection] = useState<Record<string, boolean>>({});
  const [bulkApproving, setBulkApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);

  // Filter data by field from page, then by verdict filter
  const filteredData = useMemo(() => {
    let data = verifications.filter(v => v.field === field);
    if (verdictFilter !== 'all') {
      data = data.filter(v => v.verdict === verdictFilter);
    }
    return data;
  }, [verifications, field, verdictFilter]);

  // Compute summary stats from field-filtered data
  const stats = useMemo(() => {
    const fieldData = verifications.filter(v => v.field === field);
    const verified = fieldData.filter(v => v.verdict === 'verified').length;
    const needsReview = fieldData.filter(v => v.verdict === 'needs_review').length;
    const incorrect = fieldData.filter(v => v.verdict === 'incorrect').length;
    return { verified, needsReview, incorrect, total: fieldData.length };
  }, [verifications, field]);

  // Column definitions
  const columns = useMemo<ColumnDef<VerificationItem>[]>(
    () => [
      {
        id: 'select',
        header: ({ table }) => (
          <Checkbox
            checked={table.getIsAllPageRowsSelected()}
            onCheckedChange={value => table.toggleAllPageRowsSelected(!!value)}
          />
        ),
        cell: ({ row }) => (
          <Checkbox
            checked={row.getIsSelected()}
            onCheckedChange={value => row.toggleSelected(!!value)}
          />
        ),
        enableSorting: false,
      },
      {
        accessorKey: 'field',
        header: 'Field',
        cell: ({ getValue }) => (
          <span className='capitalize font-medium'>{getValue<string>()}</span>
        ),
      },
      {
        accessorKey: 'original',
        header: 'Original',
        cell: ({ getValue }) => <span className='text-sm font-mono'>{getValue<string>()}</span>,
      },
      {
        id: 'matched_display',
        header: 'Matched',
        accessorFn: row => formatMatched(row.matched),
        cell: ({ getValue }) => <span className='text-sm'>{getValue<string>()}</span>,
      },
      {
        accessorKey: 'match_type',
        header: 'Match Type',
        cell: ({ getValue }) => (
          <Badge variant='outline' className='text-xs'>
            {getValue<string>()}
          </Badge>
        ),
      },
      {
        accessorKey: 'verdict',
        header: 'Verdict',
        cell: ({ getValue }) => <VerdictBadge verdict={getValue<VerificationItem['verdict']>()} />,
      },
      {
        accessorKey: 'confidence',
        header: 'Confidence',
        cell: ({ getValue }) => {
          const val = getValue<number>();
          return <span className='text-sm tabular-nums'>{val.toFixed(2)}</span>;
        },
      },
      {
        id: 'reasoning',
        header: 'Reasoning',
        accessorFn: row => row.reasoning,
        cell: ({ row }) => (
          <div className='space-y-1'>
            <ExpandableText text={row.original.reasoning} />
            {row.original.source_url && (
              <a
                href={row.original.source_url}
                target='_blank'
                rel='noopener noreferrer'
                className='block text-xs text-blue-600 hover:text-blue-800 truncate max-w-xs'
                title={row.original.source_url}
              >
                {row.original.source_url}
              </a>
            )}
          </div>
        ),
        enableSorting: false,
      },
    ],
    []
  );

  const table = useReactTable({
    data: filteredData,
    columns,
    state: { sorting, rowSelection },
    onSortingChange: setSorting,
    onRowSelectionChange: setRowSelection,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    enableRowSelection: true,
    initialState: { pagination: { pageSize: 50 } },
  });

  // Bulk approve handler
  const selectedRows = table.getSelectedRowModel().rows;
  const selectedVerified = selectedRows.filter(r => r.original.verdict === 'verified');

  const handleBulkApprove = useCallback(async () => {
    if (selectedVerified.length === 0) return;
    setBulkApproving(true);
    setApproveError(null);

    // Group by field
    const byField: Record<
      string,
      Array<{ original: string; matched: Record<string, unknown> }>
    > = {};
    for (const row of selectedVerified) {
      const item = row.original;
      if (!byField[item.field]) byField[item.field] = [];
      byField[item.field].push({ original: item.original, matched: item.matched });
    }

    try {
      for (const [field, matches] of Object.entries(byField)) {
        await bulkApproveVerified(field, matches);
      }
      setRowSelection({});
      onDataRefresh();
    } catch (err) {
      setApproveError(err instanceof Error ? err.message : 'Failed to approve');
    } finally {
      setBulkApproving(false);
    }
  }, [selectedVerified, onDataRefresh]);

  return (
    <div className='space-y-4'>
      {/* Summary Stats */}
      <div className='flex flex-wrap gap-3 items-center'>
        <span className='text-sm text-gray-600'>
          <span className='font-semibold text-green-700'>{stats.verified}</span> verified
        </span>
        <span className='text-sm text-gray-600'>
          <span className='font-semibold text-amber-700'>{stats.needsReview}</span> need review
        </span>
        <span className='text-sm text-gray-600'>
          <span className='font-semibold text-red-700'>{stats.incorrect}</span> incorrect
        </span>
        <span className='text-sm text-gray-400'>({stats.total} total)</span>
      </div>

      {/* Filters + Actions */}
      <div className='flex flex-wrap gap-3 items-center'>
        <Select value={verdictFilter} onValueChange={setVerdictFilter}>
          <SelectTrigger className='w-[160px]'>
            <SelectValue placeholder='Filter verdict' />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value='all'>All verdicts</SelectItem>
            <SelectItem value='verified'>Verified</SelectItem>
            <SelectItem value='needs_review'>Needs review</SelectItem>
            <SelectItem value='incorrect'>Incorrect</SelectItem>
          </SelectContent>
        </Select>

        {selectedVerified.length > 0 && (
          <Button
            onClick={handleBulkApprove}
            disabled={bulkApproving}
            className='bg-green-600 hover:bg-green-700 text-white'
          >
            {bulkApproving ? 'Approving...' : `Approve ${selectedVerified.length} verified`}
          </Button>
        )}
        {selectedRows.length > 0 && selectedRows.length !== selectedVerified.length && (
          <span className='text-xs text-amber-600'>
            {selectedRows.length - selectedVerified.length} non-verified item(s) excluded from bulk
            approve
          </span>
        )}
        {approveError && <span className='text-xs text-red-600'>{approveError}</span>}
      </div>

      {/* Table */}
      <div className='rounded-md border overflow-x-auto'>
        <Table>
          <TableHeader>
            {table.getHeaderGroups().map(headerGroup => (
              <TableRow key={headerGroup.id}>
                {headerGroup.headers.map(header => (
                  <TableHead key={header.id}>
                    {header.isPlaceholder ? null : (
                      <button
                        className={`flex items-center gap-1 ${
                          header.column.getCanSort()
                            ? 'cursor-pointer hover:text-blue-600'
                            : 'cursor-default'
                        }`}
                        onClick={header.column.getToggleSortingHandler()}
                        disabled={!header.column.getCanSort()}
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {header.column.getCanSort() && (
                          <span className='ml-1'>
                            {{ asc: '\u2191', desc: '\u2193' }[
                              header.column.getIsSorted() as string
                            ] ?? '\u2195'}
                          </span>
                        )}
                      </button>
                    )}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map(row => (
                <TableRow key={row.id} data-state={row.getIsSelected() && 'selected'}>
                  {row.getVisibleCells().map(cell => (
                    <TableCell key={cell.id}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell colSpan={columns.length} className='h-24 text-center'>
                  No verifications match the current filters.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      {/* Pagination */}
      <div className='flex items-center justify-between'>
        <span className='text-sm text-muted-foreground'>
          {table.getFilteredSelectedRowModel().rows.length} of{' '}
          {table.getFilteredRowModel().rows.length} selected
        </span>
        <div className='flex items-center gap-2'>
          <Button
            variant='outline'
            size='sm'
            onClick={() => table.previousPage()}
            disabled={!table.getCanPreviousPage()}
          >
            Previous
          </Button>
          <span className='text-sm'>
            Page {table.getState().pagination.pageIndex + 1} of {table.getPageCount()}
          </span>
          <Button
            variant='outline'
            size='sm'
            onClick={() => table.nextPage()}
            disabled={!table.getCanNextPage()}
          >
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}

// ==========================================
// Proposals Tab
// ==========================================

interface ProposalsTableProps {
  proposals: ProposalItem[];
  field: string;
  month: string;
  onDataRefresh: () => void;
}

function ProposalsTable({ proposals, field, month, onDataRefresh }: ProposalsTableProps) {
  const [showAll, setShowAll] = useState(false);
  const [rejectingIndex, setRejectingIndex] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState('');
  const [actionLoading, setActionLoading] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  // Cards reviewed on this visit stay in place, so that no other card moves under the pointer
  const [reviewed, setReviewed] = useState<Record<number, string>>({});

  const fieldProposals = useMemo(
    () => proposals.filter(p => p.field === field),
    [proposals, field]
  );

  const [checks, setChecks] = useState<Record<number, LinkCheck>>({});
  const [checking, setChecking] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const latestCheck = useRef(0); // an answer to an older request is ignored

  const checkLinks = useCallback(
    async (refresh = false) => {
      const request = ++latestCheck.current;
      setChecking(true);
      setCheckFailed(false);
      try {
        const result = await getLinkChecks(month, field, refresh);
        if (request === latestCheck.current) setChecks(result);
      } catch {
        if (request === latestCheck.current) setCheckFailed(true);
      } finally {
        if (request === latestCheck.current) setChecking(false);
      }
    },
    [month, field]
  );

  useEffect(() => {
    setChecks({});
    setReviewed({});
    checkLinks();
  }, [checkLinks]);

  // Open proposals unless showAll: catalog problems first, then confirmed ones
  const filteredProposals = useMemo(() => {
    const shown = showAll
      ? fieldProposals
      : fieldProposals.filter(p => isOpen(p) || proposals.indexOf(p) in reviewed);
    const rank = (p: ProposalItem) =>
      isProblem(p) ? 0 : isConfirmed(checks[proposals.indexOf(p)]) ? 1 : 2;
    return [...shown].sort((a, b) => rank(a) - rank(b));
  }, [fieldProposals, showAll, checks, proposals, reviewed]);

  const problemCount = fieldProposals.filter(p => isOpen(p) && isProblem(p)).length;
  const open = useMemo(
    () => fieldProposals.filter(p => isOpen(p) && !isProblem(p)),
    [fieldProposals]
  );
  const pendingCount = open.length;
  const confirmedCount = open.filter(p => isConfirmed(checks[proposals.indexOf(p)])).length;

  const handleReplaceLink = useCallback(
    async (proposalIndex: number, url: string) => {
      setActionError(null);
      try {
        await updateLink(month, proposalIndex, url);
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to replace the link');
        throw err;
      }
      await checkLinks();
      onDataRefresh();
    },
    [month, checkLinks, onDataRefresh]
  );

  const handleAccept = useCallback(
    async (proposalIndex: number, edited?: EditedSoap) => {
      setActionLoading(proposalIndex);
      setActionError(null);
      try {
        const result = await acceptProposal(month, proposalIndex, edited);
        setReviewed(messages => ({ ...messages, [proposalIndex]: result.message }));
        onDataRefresh();
      } catch (err) {
        setActionError(errorDetail(err, 'Failed to accept'));
      } finally {
        setActionLoading(null);
      }
    },
    [month, onDataRefresh]
  );

  const handleReject = useCallback(
    async (proposalIndex: number) => {
      setActionLoading(proposalIndex);
      setActionError(null);
      try {
        await rejectProposal(month, proposalIndex, rejectReason || undefined);
        setReviewed(messages => ({
          ...messages,
          [proposalIndex]: isProblem(proposals[proposalIndex]) ? 'Dismissed' : 'Rejected',
        }));
        setRejectingIndex(null);
        setRejectReason('');
        onDataRefresh();
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to reject');
      } finally {
        setActionLoading(null);
      }
    },
    [month, proposals, rejectReason, onDataRefresh]
  );

  return (
    <div className='space-y-4'>
      {/* Summary + toggle */}
      <div className='flex flex-wrap gap-3 items-center'>
        <span className='text-sm text-gray-600'>
          <span className='font-semibold'>{pendingCount}</span> pending proposal
          {pendingCount !== 1 ? 's' : ''}
        </span>
        <span className='text-sm text-gray-400'>({fieldProposals.length} total)</span>
        {problemCount > 0 && (
          <span className='text-sm font-semibold text-red-700'>
            {`${problemCount} catalog problem${problemCount === 1 ? '' : 's'} to fix`}
          </span>
        )}
        {checking ? (
          <span className='text-sm text-gray-500'>Checking links...</span>
        ) : checkFailed ? (
          <span className='text-sm text-red-600'>The links could not be checked.</span>
        ) : (
          pendingCount > 0 && (
            <span className='text-sm text-gray-600'>
              {`${confirmedCount} confirmed, ${pendingCount - confirmedCount} to look at`}
            </span>
          )
        )}
        <Button size='sm' variant='outline' disabled={checking} onClick={() => checkLinks(true)}>
          Check links again
        </Button>
        <label className='flex items-center gap-1 text-sm text-gray-600 ml-auto cursor-pointer'>
          <Checkbox checked={showAll} onCheckedChange={v => setShowAll(!!v)} className='h-4 w-4' />
          Show reviewed and already added
        </label>
      </div>

      {actionError && (
        <div className='text-sm text-red-600 bg-red-50 px-3 py-2 rounded'>{actionError}</div>
      )}

      {/* Proposals list */}
      <div className='space-y-3'>
        {filteredProposals.length === 0 ? (
          <div className='text-center py-8 text-gray-500'>
            {fieldProposals.length === 0
              ? 'No proposals generated.'
              : 'All proposals have been reviewed.'}
          </div>
        ) : (
          filteredProposals.map((proposal, _idx) => {
            // Find the real index in the original proposals array
            const realIndex = proposals.indexOf(proposal);
            return (
              <ProposalCard
                key={`${month}|${realIndex}|${proposal.comment_id}|${proposal.brand}|${proposal.model}|${proposal.suggested_pattern}`}
                month={month}
                proposal={proposal}
                reviewed={reviewed[realIndex]}
                check={checks[realIndex]}
                onReplaceLink={handleReplaceLink}
                index={realIndex}
                onAccept={handleAccept}
                onReject={handleReject}
                rejectingIndex={rejectingIndex}
                setRejectingIndex={setRejectingIndex}
                rejectReason={rejectReason}
                setRejectReason={setRejectReason}
                actionLoading={actionLoading}
              />
            );
          })
        )}
      </div>
    </div>
  );
}

// --- Proposal Card ---

interface ProposalCardProps {
  month: string;
  proposal: ProposalItem;
  reviewed?: string;
  check?: LinkCheck;
  onReplaceLink: (index: number, url: string) => Promise<void>;
  index: number;
  onAccept: (index: number, edited?: EditedSoap) => void;
  onReject: (index: number) => void;
  rejectingIndex: number | null;
  setRejectingIndex: (index: number | null) => void;
  rejectReason: string;
  setRejectReason: (reason: string) => void;
  actionLoading: number | null;
}

function ProposalCard({
  month,
  proposal,
  reviewed,
  check,
  onReplaceLink,
  index,
  onAccept,
  onReject,
  rejectingIndex,
  setRejectingIndex,
  rejectReason,
  setRejectReason,
  actionLoading,
}: ProposalCardProps) {
  const isActedOn = !!proposal._status;
  const name = `${proposal.brand} ${proposal.model}`;
  const isLoading = actionLoading === index;
  const [draft, setDraft] = useState(() => draftOf(proposal));
  const isEditable = proposal.field === 'soap' && isOpen(proposal) && !isProblem(proposal);

  return (
    <article
      aria-label={name}
      className={`border rounded-lg p-4 flex gap-4 ${
        isActedOn
          ? 'bg-gray-50 opacity-75'
          : isProblem(proposal)
            ? 'bg-red-50 border-red-300'
            : 'bg-white'
      }`}
    >
      {check && <Photo key={check.image_url} url={check.image_url} alt={name} />}
      <div className='flex-1 min-w-0'>
        <div className='flex flex-wrap gap-2 items-center mb-2'>
          <ProposalTypeBadge type={proposal.type} />
          <span className='capitalize text-sm font-medium text-gray-700'>{proposal.field}</span>
          <ProposalStatusBadge item={proposal} />
          {proposal._in_catalog && <Badge variant='outline'>already in the catalog</Badge>}
          {check && <LinkBadge check={check} />}
          <span className='text-sm text-gray-500 ml-auto tabular-nums'>
            Confidence: {proposal.confidence.toFixed(2)}
          </span>
        </div>

        <div className='grid grid-cols-1 md:grid-cols-2 gap-3 text-sm'>
          {isProblem(proposal) && (
            <p className='md:col-span-2 text-base font-medium text-red-800'>
              {proposal.warning || proposal.research || 'Something is wrong with this entry.'}
            </p>
          )}
          {isEditable ? (
            <SoapEntryEditor
              month={month}
              index={index}
              isNewScent={proposal.type !== 'new_pattern'}
              draft={draft}
              onChange={setDraft}
            />
          ) : (
            <>
              <div>
                <span className='text-gray-500'>Brand:</span>{' '}
                <span className='font-medium'>{proposal.brand}</span>
              </div>
              <div>
                <span className='text-gray-500'>Model/Scent:</span>{' '}
                <span className='font-medium'>{proposal.model}</span>
              </div>
            </>
          )}
          {check?.listed_url && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Store listing:</span>{' '}
              <a
                href={check.listed_url}
                target='_blank'
                rel='noopener noreferrer'
                className='text-blue-600 hover:text-blue-800 underline'
              >
                {check.listed_title}
              </a>{' '}
              <span className='text-gray-500'>
                {check.listed_last_seen
                  ? `(last seen ${check.listed_last_seen.slice(0, 10)})`
                  : '(seen in a web search, no longer listed)'}
              </span>
            </div>
          )}
          {check?.title && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Page title:</span>{' '}
              <span className='font-medium'>{check.title}</span>
            </div>
          )}
          {!isEditable && proposal.suggested_pattern && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Suggested pattern:</span>{' '}
              <code className='bg-gray-100 px-2 py-0.5 rounded text-xs font-mono'>
                {proposal.suggested_pattern}
              </code>
            </div>
          )}
          {proposal.research && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Research:</span>{' '}
              <ExpandableText text={proposal.research} maxLength={120} />
            </div>
          )}
          {proposal.source_url && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Source:</span>{' '}
              <a
                href={proposal.source_url}
                target='_blank'
                rel='noopener noreferrer'
                className='text-blue-600 hover:text-blue-800 underline text-xs break-all'
              >
                {proposal.source_url}
              </a>
            </div>
          )}
          {proposal.evidence.length > 0 && (
            <div className='md:col-span-2'>
              <span className='text-gray-500'>Evidence ({proposal.evidence.length}):</span>
              <EvidenceList evidence={proposal.evidence} />
            </div>
          )}
        </div>

        {reviewed && (
          <p role='status' className='mt-3 text-sm font-medium text-green-800'>
            {reviewed}
          </p>
        )}

        {/* Actions */}
        {!isActedOn && (
          <div className='mt-3 flex flex-wrap gap-2 items-center'>
            {!isProblem(proposal) && (
              <Button
                size='sm'
                className='bg-green-600 hover:bg-green-700 text-white'
                onClick={() => onAccept(index, isEditable ? editedSoap(draft) : undefined)}
                disabled={isLoading || (isEditable && !hasPattern(draft))}
              >
                {isLoading ? 'Accepting...' : 'Accept'}
              </Button>
            )}

            {isProblem(proposal) ? (
              <Button
                size='sm'
                variant='outline'
                onClick={() => onReject(index)}
                disabled={isLoading}
              >
                Dismiss
              </Button>
            ) : rejectingIndex === index ? (
              <div className='flex items-center gap-2'>
                <Input
                  placeholder='Reason (optional)'
                  value={rejectReason}
                  onChange={e => setRejectReason(e.target.value)}
                  className='w-48 h-8 text-sm'
                />
                <Button
                  size='sm'
                  variant='destructive'
                  onClick={() => onReject(index)}
                  disabled={isLoading}
                >
                  {isLoading ? 'Rejecting...' : 'Confirm'}
                </Button>
                <Button
                  size='sm'
                  variant='ghost'
                  onClick={() => {
                    setRejectingIndex(null);
                    setRejectReason('');
                  }}
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Button
                size='sm'
                variant='outline'
                className='text-red-600 border-red-300 hover:bg-red-50'
                onClick={() => setRejectingIndex(index)}
                disabled={isLoading}
              >
                Reject
              </Button>
            )}
            {!isProblem(proposal) && <ReplaceLink onSave={url => onReplaceLink(index, url)} />}
          </div>
        )}
      </div>
    </article>
  );
}

// --- Evidence List ---

function EvidenceList({ evidence }: { evidence: string[] }) {
  const [expanded, setExpanded] = useState(false);
  const limit = 3;
  const items = expanded ? evidence : evidence.slice(0, limit);

  return (
    <ul className='mt-1 space-y-1'>
      {items.map((e, i) => (
        <li key={i} className='text-xs text-gray-600 bg-gray-50 px-2 py-1 rounded font-mono'>
          {e}
        </li>
      ))}
      {evidence.length > limit && (
        <button
          className='text-xs text-blue-600 hover:text-blue-800'
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? 'Show less' : `+${evidence.length - limit} more`}
        </button>
      )}
    </ul>
  );
}

// ==========================================
// Main Panel
// ==========================================

const AgentReviewPanel: React.FC<AgentReviewPanelProps> = ({
  verifiedData,
  proposedData,
  loading,
  month,
  field,
  onDataRefresh,
}) => {
  // Keep showing a month while it reloads after an action, but never another month's data
  const shownMonth = proposedData?.metadata.month ?? verifiedData?.metadata.month;
  if (loading && shownMonth !== month) {
    return (
      <div className='bg-white rounded-lg shadow p-8 text-center'>
        <div className='text-gray-400 text-4xl mb-4'>...</div>
        <p className='text-gray-600'>Loading agent validation data...</p>
      </div>
    );
  }

  if (!verifiedData && !proposedData) {
    return (
      <div className='bg-white rounded-lg shadow p-8 text-center'>
        <p className='text-gray-500'>
          No agent validation data found. Run <code>/validate-matches</code> first.
        </p>
      </div>
    );
  }

  const verificationCount = verifiedData?.verifications?.filter(v => v.field === field).length ?? 0;
  const proposalCount = proposedData?.proposals?.filter(p => p.field === field).length ?? 0;
  const pendingProposals =
    proposedData?.proposals?.filter(p => p.field === field && isOpen(p)).length ?? 0;

  return (
    <div className='bg-white rounded-lg shadow'>
      <div className='px-6 py-4 border-b border-gray-200'>
        <h3 className='text-lg font-medium text-gray-900'>Agent Review</h3>
        <p className='text-sm text-gray-500 mt-1'>
          Month: <span className='font-medium'>{month}</span>
          {verifiedData?.metadata.processed_at && (
            <>
              {' '}
              | Processed:{' '}
              <span className='font-medium'>
                {new Date(verifiedData.metadata.processed_at).toLocaleString()}
              </span>
            </>
          )}
        </p>
      </div>

      <div className='p-6'>
        <Tabs
          defaultValue={
            verificationCount === 0 && proposalCount > 0 ? 'proposals' : 'verifications'
          }
        >
          <TabsList>
            <TabsTrigger value='verifications'>Verifications ({verificationCount})</TabsTrigger>
            <TabsTrigger value='proposals'>
              Proposals ({pendingProposals > 0 ? `${pendingProposals} pending` : proposalCount})
            </TabsTrigger>
          </TabsList>

          <TabsContent value='verifications'>
            {verifiedData ? (
              <VerificationsTable
                verifications={verifiedData.verifications}
                field={field}
                month={month}
                onDataRefresh={onDataRefresh}
              />
            ) : (
              <p className='text-gray-500 py-4'>No verification data available.</p>
            )}
          </TabsContent>

          <TabsContent value='proposals'>
            {proposedData ? (
              <ProposalsTable
                proposals={proposedData.proposals}
                field={field}
                month={month}
                onDataRefresh={onDataRefresh}
              />
            ) : (
              <p className='text-gray-500 py-4'>No proposal data available.</p>
            )}
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
};

export default AgentReviewPanel;
