import React, { useMemo, useState, useCallback } from 'react';
import { ColumnDef, Row, SortingState } from '@tanstack/react-table';
import { DataTable } from '@/components/ui/data-table';
import { CommentDisplay } from '../domain/CommentDisplay';
import {
  MismatchItem,
  BrushMatchedData,
  isBrushMatchedData,
  AnalyzerDataItem,
  isGroupedDataItem,
} from '../../services/api';
import EnrichPhaseModal from '../ui/EnrichPhaseModal';
import HeaderFilter, { HeaderFilterOption } from '../ui/header-filter';
import { hasEnrichPhaseChanges } from '../../utils/enrichPhaseUtils';
import ExpandablePatterns from '../ui/ExpandablePatterns';
import MashupExclusionBadge from '../ui/MashupExclusionBadge';
import SampleUsageBadge from '../ui/SampleUsageBadge';
import {
  getBrushComponentPattern,
  formatBrushComponent,
  formatMatchedData,
} from '../../utils/productDataFormatter';
import {
  isGroupedSoapMashupExcluded,
  mismatchItemShowsMashupExclusion,
} from '../../utils/soapMashup';
import {
  getSoapSampleType,
  isGroupedSoapSampleUsage,
  mismatchItemShowsSampleUsage,
} from '../../utils/soapSample';

// Helper function to check if brush was split into handle/knot components
const isBrushSplit = (matched: Record<string, unknown>): boolean => {
  if (!matched || typeof matched !== 'object') return false;

  // Check if it has handle/knot components (this is the key indicator)
  const hasHandle = matched.handle && typeof matched.handle === 'object' && matched.handle !== null;
  const hasKnot = matched.knot && typeof matched.knot === 'object' && matched.knot !== null;

  // If it has both handle and knot components, it's a split brush
  if (hasHandle && hasKnot) return true;

  // Fallback: if top-level brand and model are missing, it's likely a split brush
  const hasTopLevelBrand = matched.brand && matched.brand !== null && matched.brand !== undefined;
  const hasTopLevelModel = matched.model && matched.model !== null && matched.model !== undefined;

  return !hasTopLevelBrand && !hasTopLevelModel;
};

// Helper function to determine brush type
const getBrushType = (
  matched: Record<string, unknown>
): { type: string; isValid: boolean; error?: string } => {
  // No matched data or empty/invalid structure: show as Unmatched (same as razors, blades, soaps)
  if (!matched || typeof matched !== 'object') {
    return { type: 'Unmatched', isValid: true };
  }

  const hasTopLevelBrand = matched.brand && matched.brand !== null && matched.brand !== undefined;
  const hasTopLevelModel = matched.model && matched.model !== null && matched.model !== undefined;
  const hasHandle = matched.handle && typeof matched.handle === 'object' && matched.handle !== null;
  const hasKnot = matched.knot && typeof matched.knot === 'object' && matched.knot !== null;

  // Get handle and knot brands for validation
  const handleBrand = hasHandle ? (matched.handle as Record<string, unknown>).brand : null;
  const knotBrand = hasKnot ? (matched.knot as Record<string, unknown>).brand : null;

  // Complete brush: has top-level brand and model
  if (hasTopLevelBrand && hasTopLevelModel) {
    return { type: 'Complete', isValid: true };
  }

  // Single maker: has top-level brand (model can be null), and handle/knot brands match main brand
  if (hasTopLevelBrand && hasHandle && hasKnot) {
    const mainBrand = String(matched.brand);
    const handleBrandStr = handleBrand ? String(handleBrand) : null;
    const knotBrandStr = knotBrand ? String(knotBrand) : null;

    if (handleBrandStr === mainBrand && knotBrandStr === mainBrand) {
      return { type: 'Single Maker', isValid: true };
    } else if (handleBrandStr === mainBrand || knotBrandStr === mainBrand) {
      // Partial match - this is a validation error
      return {
        type: 'Single Maker',
        isValid: false,
        error: `Brand mismatch: main=${mainBrand}, handle=${handleBrandStr}, knot=${knotBrandStr}`,
      };
    }
  }

  // Single component: has top-level model but no brand (fiber detection)
  if (!hasTopLevelBrand && hasTopLevelModel) {
    return { type: 'Unknown Maker', isValid: true };
  }

  // Composite: no top-level brand/model, but has handle/knot sections
  if (!hasTopLevelBrand && !hasTopLevelModel && hasHandle && hasKnot) {
    // Check if handle and knot brands are the same
    if (handleBrand && knotBrand && handleBrand === knotBrand) {
      // Business rule: When handle and knot have the same brand,
      // the backend should automatically set that brand at the top level
      // This is now handled correctly in the backend, so treat as valid
      return { type: 'Composite (Same Brand)', isValid: true };
    } else if (handleBrand && knotBrand && handleBrand !== knotBrand) {
      // Valid composite: different brands
      return { type: 'Composite', isValid: true };
    }
    return { type: 'Composite', isValid: true };
  }

  // Matched data doesn't fit known brush structure: show as Unmatched (same as other product types)
  return { type: 'Unmatched', isValid: true };
};

interface MismatchAnalyzerDataTableProps {
  data: AnalyzerDataItem[];
  field: string; // Add field prop
  onCommentClick?: (commentId: string, allCommentIds?: string[]) => void;
  commentLoading?: boolean;
  selectedItems?: Set<string>;
  onItemSelection?: (itemKey: string, selected: boolean) => void;
  isItemConfirmed?: (item: MismatchItem) => boolean;
  onVisibleRowsChange?: (visibleRows: AnalyzerDataItem[]) => void;
  matched_data_map?: Record<string, Record<string, any>>;
  onBrushSplitClick?: (item: MismatchItem) => void;
  activeRowIndex?: number;
  keyboardNavigationEnabled?: boolean;
  sorting?: SortingState;
  onSortingChange?: (sorting: SortingState) => void;
  globalFilter?: string;
  onGlobalFilterChange?: (value: string) => void;
  useRegexMode?: boolean;
  onUseRegexModeChange?: (value: boolean) => void;
  matchTypeFilter?: Set<string>;
  onMatchTypeFilterChange?: (filter: Set<string>) => void;
  brushTypeFilter?: Set<string>;
  onBrushTypeFilterChange?: (filter: Set<string>) => void;
  strategyFilter?: Set<string>;
  onStrategyFilterChange?: (filter: Set<string>) => void;
  failedItemKeys?: Set<string>;
}

const MismatchAnalyzerDataTable: React.FC<MismatchAnalyzerDataTableProps> = ({
  data,
  field,
  onCommentClick,
  commentLoading,
  selectedItems = new Set(),
  onItemSelection,
  isItemConfirmed,
  onVisibleRowsChange,
  matched_data_map: _matched_data_map, // Prefix with underscore to indicate intentionally unused
  onBrushSplitClick,
  activeRowIndex = -1,
  keyboardNavigationEnabled = false,
  sorting: externalSorting,
  onSortingChange,
  globalFilter: externalGlobalFilter,
  onGlobalFilterChange,
  useRegexMode: externalUseRegexMode,
  onUseRegexModeChange,
  matchTypeFilter: externalMatchTypeFilter,
  onMatchTypeFilterChange,
  brushTypeFilter: externalBrushTypeFilter,
  onBrushTypeFilterChange,
  strategyFilter: externalStrategyFilter,
  onStrategyFilterChange,
  failedItemKeys,
}) => {
  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [modalData, setModalData] = useState<{
    originalData: Record<string, any>;
    enrichedData: Record<string, any>;
    originalText: string;
  } | null>(null);

  // Header filter state - use external if provided, otherwise internal
  const [internalMatchTypeFilter, setInternalMatchTypeFilter] = useState<Set<string>>(new Set());
  const [internalBrushTypeFilter, setInternalBrushTypeFilter] = useState<Set<string>>(new Set());
  const [internalStrategyFilter, setInternalStrategyFilter] = useState<Set<string>>(new Set());

  const matchTypeFilter =
    externalMatchTypeFilter !== undefined ? externalMatchTypeFilter : internalMatchTypeFilter;
  const setMatchTypeFilter = onMatchTypeFilterChange || setInternalMatchTypeFilter;
  const brushTypeFilter =
    externalBrushTypeFilter !== undefined ? externalBrushTypeFilter : internalBrushTypeFilter;
  const setBrushTypeFilter = onBrushTypeFilterChange || setInternalBrushTypeFilter;
  const strategyFilter =
    externalStrategyFilter !== undefined ? externalStrategyFilter : internalStrategyFilter;
  const setStrategyFilter = onStrategyFilterChange || setInternalStrategyFilter;

  // Sorting state - use external if provided, otherwise internal
  const [internalSorting, setInternalSorting] = useState<SortingState>([]);
  const sorting = externalSorting !== undefined ? externalSorting : internalSorting;
  const setSorting = onSortingChange || setInternalSorting;

  // Helper function to safely get strategy field
  const getStrategyField = (item: MismatchItem): string => {
    // The API now provides the strategy directly at the item level
    return item.matched_by_strategy || 'unknown';
  };

  // Generate filter options from data
  const matchTypeOptions = useMemo((): HeaderFilterOption[] => {
    const typeCounts = new Map<string, number>();

    data.forEach(item => {
      const matchType = item.match_type || 'unknown';
      typeCounts.set(matchType, (typeCounts.get(matchType) || 0) + 1);
    });

    return Array.from(typeCounts.entries()).map(([value, count]) => ({
      value,
      label: value.charAt(0).toUpperCase() + value.slice(1).replace(/_/g, ' '),
      count,
    }));
  }, [data]);

  const brushTypeOptions = useMemo((): HeaderFilterOption[] => {
    if (field !== 'brush') return [];

    const typeCounts = new Map<string, number>();

    data.forEach(item => {
      if (isGroupedDataItem(item)) return; // grouped rows are soap-only
      const brushType = getBrushType(item.matched);
      const type = brushType.type || 'Unknown';
      typeCounts.set(type, (typeCounts.get(type) || 0) + 1);
    });

    return Array.from(typeCounts.entries()).map(([value, count]) => ({
      value,
      label: value,
      count,
    }));
  }, [data, field]);

  const strategyOptions = useMemo((): HeaderFilterOption[] => {
    if (field !== 'brush') return [];

    const strategyCounts = new Map<string, number>();

    data.forEach(item => {
      if (isGroupedDataItem(item)) return; // grouped rows are soap-only
      const strategy = getStrategyField(item);
      strategyCounts.set(strategy, (strategyCounts.get(strategy) || 0) + 1);
    });

    return Array.from(strategyCounts.entries()).map(([value, count]) => ({
      value,
      label: value,
      count,
    }));
  }, [data, field]);

  // Apply filters to data
  const filteredData = useMemo(() => {
    return data.filter(item => {
      // Apply match type filter
      if (matchTypeFilter.size > 0) {
        const matchType = item.match_type || 'unknown';
        if (!matchTypeFilter.has(matchType)) return false;
      }

      // Apply brush type filter (only for brush field)
      if (field === 'brush' && brushTypeFilter.size > 0) {
        if (isGroupedDataItem(item)) return false; // grouped rows are soap-only
        const brushType = getBrushType(item.matched);
        if (!brushTypeFilter.has(brushType.type)) return false;
      }

      // Apply strategy filter (only for brush field)
      if (field === 'brush' && strategyFilter.size > 0) {
        if (isGroupedDataItem(item)) return false; // grouped rows are soap-only
        const strategy = getStrategyField(item);
        if (!strategyFilter.has(strategy)) return false;
      }

      return true;
    });
  }, [data, matchTypeFilter, brushTypeFilter, strategyFilter, field]);

  const getMismatchTypeIcon = (mismatchType?: string) => {
    switch (mismatchType) {
      case 'multiple_patterns':
        return '🔄';
      case 'levenshtein_distance':
        return '📏';
      case 'low_confidence':
        return '⚠️';
      case 'regex_match':
        return '🔍';
      case 'potential_mismatch':
        return '❌';
      case 'perfect_regex_matches':
        return '✨';
      case 'exact_matches':
        return '✅';
      case 'unmatched':
        return '⬜';
      case 'intentionally_unmatched':
        return '🚫';
      default:
        return '❓';
    }
  };

  const getMismatchTypeColor = (mismatchType?: string) => {
    switch (mismatchType) {
      case 'multiple_patterns':
        return 'text-blue-600';
      case 'levenshtein_distance':
        return 'text-yellow-600';
      case 'low_confidence':
        return 'text-orange-600';
      case 'regex_match':
        return 'text-green-600';
      case 'potential_mismatch':
        return 'text-red-600';
      case 'perfect_regex_matches':
        return 'text-purple-600';
      case 'exact_matches':
        return 'text-green-600';
      case 'invalid_match_data':
        return 'text-red-600';
      case 'empty_original':
        return 'text-red-600';
      case 'no_match_found':
        return 'text-red-600';
      case 'unmatched':
        return 'text-amber-600';
      case 'intentionally_unmatched':
        return 'text-slate-600';
      default:
        return 'text-gray-600';
    }
  };

  const getMismatchTypeDisplay = (mismatchType?: string) => {
    if (!mismatchType || mismatchType === 'good_match') return 'Good Match';

    switch (mismatchType) {
      case 'invalid_match_data':
        return 'Invalid Match Data';
      case 'empty_original':
        return 'Empty Original';
      case 'no_match_found':
        return 'No Match Found';
      case 'low_confidence':
        return 'Low Confidence';
      case 'multiple_patterns':
        return 'Multiple Patterns';
      case 'levenshtein_distance':
        return 'Levenshtein Distance';
      case 'regex_match':
        return 'Regex Match';
      case 'potential_mismatch':
        return 'Potential Mismatch';
      case 'perfect_regex_matches':
        return 'Perfect Regex Matches';
      case 'exact_matches':
        return 'Exact Match';
      case 'unmatched':
        return 'Unmatched';
      case 'intentionally_unmatched':
        return 'Intentionally Unmatched';
      default:
        return mismatchType;
    }
  };

  const truncateText = (text: string, maxLength: number = 50) => {
    if (!text || text.length <= maxLength) return text;
    return text.substring(0, maxLength) + '...';
  };

  const handleVisibleRowsChange = useCallback(
    (rows: AnalyzerDataItem[]) => {
      onVisibleRowsChange?.(rows);
    },
    [onVisibleRowsChange]
  );

  // Handle row selection changes from DataTable
  const handleSelectionChange = useCallback(
    (selectedRows: AnalyzerDataItem[]) => {
      if (!onItemSelection) return;

      // Convert selected rows to item keys
      const selectedKeys = new Set(
        selectedRows.map(item => {
          if (isGroupedDataItem(item)) {
            return `${field}:${item.matched_string?.toLowerCase() || 'unknown'}`;
          } else {
            return `${field}:${item.original?.toLowerCase() || 'unknown'}`;
          }
        })
      );

      // Update all items to match the new selection state
      filteredData.forEach(item => {
        const itemKey = isGroupedDataItem(item)
          ? `${field}:${item.matched_string?.toLowerCase() || 'unknown'}`
          : `${field}:${item.original?.toLowerCase() || 'unknown'}`;
        const shouldBeSelected = selectedKeys.has(itemKey);
        const isCurrentlySelected = selectedItems.has(itemKey);

        if (shouldBeSelected !== isCurrentlySelected) {
          onItemSelection(itemKey, shouldBeSelected);
        }
      });
    },
    [onItemSelection, field, filteredData, selectedItems]
  );

  // Create initial row selection state for DataTable
  const initialRowSelection = useMemo(() => {
    const selection: Record<string, boolean> = {};
    filteredData.forEach((item, index) => {
      // Generate key based on data type
      const itemKey = isGroupedDataItem(item)
        ? `${field}:${item.matched_string?.toLowerCase() || 'unknown'}`
        : `${field}:${item.original?.toLowerCase() || 'unknown'}`;
      if (selectedItems.has(itemKey)) {
        selection[index.toString()] = true;
      }
    });
    return selection;
  }, [filteredData, field, selectedItems]);

  // Create external row selection state for DataTable
  const externalRowSelection = useMemo(() => {
    const selection: Record<string, boolean> = {};
    filteredData.forEach((item, index) => {
      // Generate key based on data type
      const itemKey = isGroupedDataItem(item)
        ? `${field}:${item.matched_string?.toLowerCase() || 'unknown'}`
        : `${field}:${item.original?.toLowerCase() || 'unknown'}`;
      if (selectedItems.has(itemKey)) {
        selection[index.toString()] = true;
      }
    });
    return selection;
  }, [filteredData, field, selectedItems]);

  // Stabilize the data to prevent unnecessary re-renders
  const stableData = useMemo(() => filteredData, [filteredData]);

  const columns = useMemo(() => {
    // Check if any items are grouped to determine header label
    const hasGroupedItems = data.some(item => isGroupedDataItem(item));
    const firstColumnHeader = hasGroupedItems ? 'Matched' : 'Original';

    const baseColumns: ColumnDef<AnalyzerDataItem>[] = [
      // Selection column
      ...(onItemSelection
        ? [
            {
              id: 'selection',
              header: () => {
                // For now, use all data since we can't easily access visible rows from header
                // This will be fixed in a future update when we can pass table context
                return (
                  <div className='flex items-center gap-2'>
                    <span>Select</span>
                  </div>
                );
              },
              cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
                const item = row.original;
                // Generate key based on data type
                const itemKey = isGroupedDataItem(item)
                  ? `${field}:${item.matched_string?.toLowerCase() || 'unknown'}`
                  : `${field}:${item.original?.toLowerCase() || 'unknown'}`;
                const isSelected = selectedItems.has(itemKey);

                return (
                  <input
                    type='checkbox'
                    checked={isSelected}
                    onChange={e => onItemSelection?.(itemKey, e.target.checked)}
                    className='rounded border-gray-300 text-blue-600 focus:ring-blue-500'
                  />
                );
              },
              enableSorting: false,
            },
          ]
        : []),

      // Status column
      ...(isItemConfirmed
        ? [
            {
              id: 'status',
              header: 'Status',
              cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
                const item = row.original;
                // Only show status for regular items, not grouped data
                if (isGroupedDataItem(item)) {
                  return <span className='text-gray-400'>N/A</span>;
                }
                const isConfirmed = isItemConfirmed(item);

                return (
                  <div className='flex items-center'>
                    {isConfirmed ? (
                      <span className='inline-flex items-center px-2 py-1 text-xs font-semibold rounded-full bg-green-100 text-green-800'>
                        ✅ Confirmed
                      </span>
                    ) : (
                      <span className='inline-flex items-center px-2 py-1 text-xs font-semibold rounded-full bg-yellow-100 text-yellow-800'>
                        ⚠️ Unconfirmed
                      </span>
                    )}
                  </div>
                );
              },
            },
          ]
        : []),
      {
        accessorKey: 'count',
        header: 'Count',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          const count = isGroupedDataItem(item) ? item.total_count : item.count || 1;
          return (
            <span className='inline-flex items-center px-2 py-1 text-xs font-semibold rounded-full bg-gray-100 text-gray-800'>
              {count}
            </span>
          );
        },
      },
      {
        accessorKey: 'mismatch_type',
        header: 'Type',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          // For grouped data, show a different icon and text
          if (isGroupedDataItem(item)) {
            return (
              <div className='flex items-center'>
                <span className='text-lg mr-2'>📊</span>
                <span className='text-sm font-medium text-blue-600'>Grouped</span>
              </div>
            );
          }
          return (
            <div className='flex items-center'>
              <span className='text-lg mr-2'>{getMismatchTypeIcon(item.mismatch_type)}</span>
              <span className={`text-sm font-medium ${getMismatchTypeColor(item.mismatch_type)}`}>
                {getMismatchTypeDisplay(item.mismatch_type)}
              </span>
            </div>
          );
        },
      },
      {
        id: 'original_content',
        accessorFn: (row: AnalyzerDataItem) => {
          // For grouped data, use matched_string for sorting
          if (isGroupedDataItem(row)) {
            return row.matched_string;
          }
          // For regular data, use original
          return row.original;
        },
        header: firstColumnHeader,
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          // For grouped data, show matched_string instead of original
          if (isGroupedDataItem(item)) {
            return (
              <div className='font-medium text-gray-900 flex items-start gap-2'>
                <span>{item.matched_string}</span>
                <div className='flex flex-col items-start gap-1 shrink-0'>
                  {isGroupedSoapSampleUsage(field, item) && (
                    <SampleUsageBadge sampleType={getSoapSampleType(item)} />
                  )}
                  {isGroupedSoapMashupExcluded(field, item) && <MashupExclusionBadge />}
                </div>
              </div>
            );
          }

          // For brush field, add click-to-edit functionality
          if (field === 'brush' && onBrushSplitClick) {
            return (
              <div
                className='text-sm text-gray-900 cursor-pointer hover:bg-blue-50 hover:text-blue-700 p-1 rounded border border-transparent hover:border-blue-200 transition-colors'
                onClick={() => onBrushSplitClick(item)}
                title={item.original}
              >
                ✏️ {item.original}
              </div>
            );
          }

          return (
            <div className='text-sm text-gray-900 flex items-start gap-2' title={item.original}>
              <span>{item.original}</span>
              <div className='flex flex-col items-start gap-1 shrink-0'>
                {mismatchItemShowsSampleUsage(field, item) && (
                  <SampleUsageBadge sampleType={getSoapSampleType(item)} />
                )}
                {mismatchItemShowsMashupExclusion(field, item) && <MashupExclusionBadge />}
              </div>
            </div>
          );
        },
      },
      // Only show matched column for non-grouped data
      ...(data.some(item => !isGroupedDataItem(item))
        ? [
            {
              accessorKey: 'matched',
              header: 'Matched',
              sortingFn: (rowA: Row<AnalyzerDataItem>, rowB: Row<AnalyzerDataItem>) => {
                const text = (item: AnalyzerDataItem) =>
                  isGroupedDataItem(item)
                    ? item.matched_string
                    : formatMatchedData(item.matched, field, item.enriched);
                return text(rowA.original).localeCompare(text(rowB.original));
              },
              cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
                const item = row.original;

                // Only show for non-grouped data
                if (isGroupedDataItem(item)) {
                  return null;
                }

                const formattedData = formatMatchedData(item.matched, field, item.enriched);

                const showMashupExclusion = mismatchItemShowsMashupExclusion(field, item);
                const showSampleUsage = mismatchItemShowsSampleUsage(field, item);
                const sampleType = getSoapSampleType(item);

                // Check if there are enrich-phase changes using the enriched data from the API response
                const hasChanges =
                  item.enriched &&
                  hasEnrichPhaseChanges(
                    item.matched as Record<string, any>,
                    item.enriched as Record<string, any>,
                    field
                  );

                const handleEnrichClick = () => {
                  if (hasChanges) {
                    setModalData({
                      originalData: item.matched as Record<string, any>,
                      enrichedData: item.enriched as Record<string, any>,
                      originalText: item.original,
                    });
                    setModalOpen(true);
                  }
                };

                const statusIndicators =
                  showSampleUsage || showMashupExclusion ? (
                    <div className='flex flex-col items-start gap-1 shrink-0 ml-2'>
                      {showSampleUsage ? <SampleUsageBadge sampleType={sampleType} /> : null}
                      {showMashupExclusion ? <MashupExclusionBadge /> : null}
                    </div>
                  ) : null;

                // For brush field, render with line breaks
                if (field === 'brush' && formattedData.includes('\n')) {
                  const content = (
                    <div className='flex items-start gap-2'>
                      <div
                        className={`text-sm text-gray-900 flex-1 ${hasChanges ? 'border-l-4 border-blue-500 pl-2 bg-blue-50 cursor-pointer hover:bg-blue-100' : ''}`}
                        onClick={hasChanges ? handleEnrichClick : undefined}
                        title={formattedData}
                      >
                        {hasChanges && <span className='text-blue-600 text-xs mr-1'>🔄</span>}
                        {formattedData.split('\n').map((line, index) => (
                          <div key={index} className={index > 0 ? 'mt-1' : ''}>
                            {line}
                          </div>
                        ))}
                      </div>
                      {statusIndicators}
                    </div>
                  );

                  return content;
                }

                // For other fields, use the original rendering
                const content = (
                  <div className='flex items-center gap-2'>
                    <div
                      className={`text-sm text-gray-900 flex-1 ${hasChanges ? 'border-l-4 border-blue-500 pl-2 bg-blue-50 cursor-pointer hover:bg-blue-100' : ''}`}
                      onClick={hasChanges ? handleEnrichClick : undefined}
                      title={formattedData}
                    >
                      {hasChanges && <span className='text-blue-600 text-xs mr-1'>🔄</span>}
                      <span>{formattedData}</span>
                    </div>
                    {statusIndicators}
                  </div>
                );

                return content;
              },
            },
          ]
        : []),
    ];

    // Add format column for blade field to show which format section the entry will be placed in
    if (field === 'blade') {
      baseColumns.push({
        id: 'format',
        accessorFn: (row: AnalyzerDataItem) => {
          if (isGroupedDataItem(row)) return '';
          const matched = row.matched as Record<string, unknown>;
          return String(matched?.format ?? 'DE');
        },
        header: () => (
          <div className='flex items-center gap-1 group'>
            <span>Format</span>
            <span
              className='text-gray-400 text-xs cursor-help'
              title='Shows which format section this blade will be placed in when marked as correct (e.g., DE, GEM, AC)'
            >
              ℹ️
            </span>
          </div>
        ),
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          const matched = item.matched as Record<string, unknown>;
          const format = String(matched?.format ?? 'DE');

          // Color-code different formats for better visibility
          const getFormatColor = (fmt: string) => {
            switch (fmt.toUpperCase()) {
              case 'DE':
                return 'bg-blue-100 text-blue-800';
              case 'GEM':
                return 'bg-green-100 text-green-800';
              case 'AC':
                return 'bg-purple-100 text-purple-800';
              case 'INJECTOR':
                return 'bg-orange-100 text-orange-800';
              case 'HAIR SHAPER':
                return 'bg-red-100 text-red-800';
              case 'FHS':
                return 'bg-indigo-100 text-indigo-800';
              case 'A77':
                return 'bg-pink-100 text-pink-800';
              case 'HALF DE':
                return 'bg-yellow-100 text-yellow-800';
              default:
                return 'bg-gray-100 text-gray-800';
            }
          };

          return (
            <div className='text-sm'>
              <span
                className={`inline-flex items-center px-2 py-1 text-xs font-semibold rounded-full ${getFormatColor(format)}`}
                title={`This blade will be placed in the ${format} format section when marked as correct`}
              >
                {format}
              </span>
            </div>
          );
        },
      });
    }

    // Add match_type column
    baseColumns.push({
      accessorKey: 'match_type',
      header: () => (
        <HeaderFilter
          title='Match Type'
          options={matchTypeOptions}
          selectedValues={matchTypeFilter}
          onSelectionChange={setMatchTypeFilter}
          searchPlaceholder='Search match types...'
          onSort={() => {
            const currentSort = sorting.find(s => s.id === 'match_type');
            const newDirection = !currentSort ? 'asc' : currentSort.desc ? null : 'desc';
            setSorting(newDirection ? [{ id: 'match_type', desc: newDirection === 'desc' }] : []);
          }}
          sortDirection={(() => {
            const currentSort = sorting.find(s => s.id === 'match_type');
            if (!currentSort) return null;
            return currentSort.desc ? 'desc' : 'asc';
          })()}
        />
      ),
      cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
        const item = row.original;
        return (
          <span className='inline-flex px-2 py-1 text-xs font-semibold rounded-full bg-blue-100 text-blue-800'>
            {item.match_type}
          </span>
        );
      },
    });

    // Add brush-specific columns if field is brush
    if (field === 'brush') {
      // Add brush type column
      baseColumns.push({
        id: 'brush_type',
        accessorFn: row => {
          if (isGroupedDataItem(row)) return '';
          const brushType = getBrushType(row.matched);
          return brushType.type;
        },
        header: () => (
          <HeaderFilter
            title='Brush Type'
            options={brushTypeOptions}
            selectedValues={brushTypeFilter}
            onSelectionChange={setBrushTypeFilter}
            searchPlaceholder='Search brush types...'
            onSort={() => {
              const currentSort = sorting.find(s => s.id === 'brush_type');
              const newDirection = !currentSort ? 'asc' : currentSort.desc ? null : 'desc';
              setSorting(newDirection ? [{ id: 'brush_type', desc: newDirection === 'desc' }] : []);
            }}
            sortDirection={(() => {
              const currentSort = sorting.find(s => s.id === 'brush_type');
              if (!currentSort) return null;
              return currentSort.desc ? 'desc' : 'asc';
            })()}
          />
        ),
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          const brushType = getBrushType(item.matched);
          const isUnmatched = brushType.type === 'Unmatched';
          const pillClass = isUnmatched
            ? 'bg-blue-100 text-blue-800'
            : brushType.isValid
              ? 'bg-green-100 text-green-800'
              : 'bg-red-100 text-red-800';

          return (
            <div className='text-sm max-w-xs'>
              <span
                className={`inline-flex items-center justify-center text-center px-2 py-1 text-xs font-semibold rounded-full whitespace-normal ${pillClass}`}
              >
                {brushType.type}
              </span>
              {!brushType.isValid && brushType.error && (
                <div className='mt-1 text-xs text-red-600 font-mono'>{brushType.error}</div>
              )}
            </div>
          );
        },
      });

      // Add strategy column for brush field
      baseColumns.push({
        id: 'strategy',
        accessorFn: row => {
          if (isGroupedDataItem(row)) return '';
          return getStrategyField(row);
        },
        header: () => (
          <HeaderFilter
            title='Strategy'
            options={strategyOptions}
            selectedValues={strategyFilter}
            onSelectionChange={setStrategyFilter}
            searchPlaceholder='Search strategies...'
            onSort={() => {
              const currentSort = sorting.find(s => s.id === 'strategy');
              const newDirection = !currentSort ? 'asc' : currentSort.desc ? null : 'desc';
              setSorting(newDirection ? [{ id: 'strategy', desc: newDirection === 'desc' }] : []);
            }}
            sortDirection={(() => {
              const currentSort = sorting.find(s => s.id === 'strategy');
              if (!currentSort) return null;
              return currentSort.desc ? 'desc' : 'asc';
            })()}
          />
        ),
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          const strategy = getStrategyField(item);

          // Color-code different strategies for better visibility
          const getStrategyColor = (strat: string) => {
            switch (strat) {
              case 'known_brush':
                return 'bg-blue-100 text-blue-800';
              case 'handle_only':
                return 'bg-green-100 text-green-800';
              case 'knot_only':
                return 'bg-purple-100 text-purple-800';
              case 'split_brush':
                return 'bg-orange-100 text-orange-800';
              case 'FiberFallbackStrategy':
                return 'bg-yellow-100 text-yellow-800';
              case 'KnotSizeFallbackStrategy':
                return 'bg-indigo-100 text-indigo-800';
              case 'unknown':
                return 'bg-gray-100 text-gray-800';
              default:
                return 'bg-gray-100 text-gray-800';
            }
          };

          return (
            <div className='text-sm'>
              <span
                className={`inline-flex items-center px-2 py-1 text-xs font-semibold rounded-full ${getStrategyColor(strategy)}`}
                title={`Matched using strategy: ${strategy}`}
              >
                {strategy}
              </span>
            </div>
          );
        },
      });

      // Always show brush pattern column
      baseColumns.push({
        id: 'brush_pattern',
        accessorFn: row => {
          if (isGroupedDataItem(row)) return '';
          return row.pattern || '';
        },
        header: 'Brush Pattern',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          const patternText = item.pattern || '';
          return (
            <div
              className='text-sm text-gray-500 max-w-xs font-mono relative truncate'
              title={patternText}
            >
              {truncateText(patternText, 40)}
            </div>
          );
        },
      });

      // Always show handle/knot columns for brush fields
      baseColumns.push(
        {
          id: 'handle',
          accessorFn: row => {
            if (isGroupedDataItem(row)) return '';
            return formatBrushComponent(row.matched, 'handle');
          },
          header: 'Handle',
          cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
            const item = row.original;
            if (isGroupedDataItem(item)) return null;
            const handleText = formatBrushComponent(item.matched, 'handle');
            return (
              <div className='text-sm text-gray-900' title={handleText}>
                {handleText}
              </div>
            );
          },
        },
        {
          id: 'handle_pattern',
          accessorFn: row => {
            if (isGroupedDataItem(row)) return '';
            return getBrushComponentPattern(row.matched, 'handle');
          },
          header: 'Handle Pattern',
          cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
            const item = row.original;
            if (isGroupedDataItem(item)) return null;
            const patternText = getBrushComponentPattern(item.matched, 'handle');
            return (
              <div className='text-sm text-gray-500 font-mono' title={patternText}>
                {patternText}
              </div>
            );
          },
        },
        {
          id: 'knot',
          accessorFn: row => {
            if (isGroupedDataItem(row)) return '';
            return formatBrushComponent(row.matched, 'knot');
          },
          header: 'Knot',
          cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
            const item = row.original;
            if (isGroupedDataItem(item)) return null;
            const knotText = formatBrushComponent(item.matched, 'knot');
            return (
              <div className='text-sm text-gray-900' title={knotText}>
                {knotText}
              </div>
            );
          },
        },
        {
          id: 'knot_pattern',
          accessorFn: row => {
            if (isGroupedDataItem(row)) return '';
            return getBrushComponentPattern(row.matched, 'knot');
          },
          header: 'Knot Pattern',
          cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
            const item = row.original;
            if (isGroupedDataItem(item)) return null;
            const patternText = getBrushComponentPattern(item.matched, 'knot');
            return (
              <div className='text-sm text-gray-500 font-mono' title={patternText}>
                {patternText}
              </div>
            );
          },
        }
      );
    } else {
      // For non-brush fields, keep the original pattern column
      baseColumns.push({
        accessorKey: 'pattern',
        header: 'Pattern',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          return <div className='text-sm text-gray-500 font-mono'>{item.pattern}</div>;
        },
      });
    }

    // Add common columns
    baseColumns.push(
      {
        accessorKey: 'confidence',
        header: 'Confidence',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          return (
            <span className='text-sm text-gray-900'>
              {item.confidence ? `${Math.round(item.confidence * 100)}%` : 'N/A'}
            </span>
          );
        },
      },
      {
        accessorKey: 'comment_ids',
        header: 'Comments',
        cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
          const item = row.original;
          if (isGroupedDataItem(item)) return null;
          const commentIds = item.comment_ids || [];
          const photoUrl = !isGroupedDataItem(item) ? item.sotd_photo_url : undefined;

          return (
            <CommentDisplay
              commentIds={commentIds}
              onCommentClick={commentId => onCommentClick?.(commentId, commentIds)}
              commentLoading={commentLoading}
              photoUrl={photoUrl}
            />
          );
        },
      }
    );

    // Add patterns column for grouped data
    baseColumns.push({
      id: 'patterns',
      header: 'Normalized Patterns',
      cell: ({ row }: { row: Row<AnalyzerDataItem> }) => {
        const item = row.original;
        if (!isGroupedDataItem(item)) {
          return <span className='text-gray-400'>N/A</span>;
        }

        return (
          <ExpandablePatterns
            topPatterns={item.top_patterns}
            allPatterns={item.all_patterns}
            remainingCount={item.remaining_count}
            maxInitial={3}
          />
        );
      },
      enableSorting: false,
    });

    return baseColumns;
  }, [
    data,
    onCommentClick,
    commentLoading,
    selectedItems,
    onItemSelection,
    isItemConfirmed,
    field,
    onBrushSplitClick,
    brushTypeOptions,
    strategyOptions,
    matchTypeFilter,
    brushTypeFilter,
    strategyFilter,
    sorting,
  ]);

  return (
    <div className='space-y-4'>
      <DataTable
        columns={columns}
        data={stableData}
        showPagination={true}
        resizable={true}
        sortable={true}
        showColumnVisibility={true}
        searchKey='search'
        initialPageSize={500}
        onVisibleRowsChange={handleVisibleRowsChange}
        sorting={sorting}
        onSortingChange={setSorting}
        enableRowClickSelection={true}
        onSelectionChange={handleSelectionChange}
        initialRowSelection={initialRowSelection}
        externalRowSelection={externalRowSelection}
        activeRowIndex={activeRowIndex}
        keyboardNavigationEnabled={keyboardNavigationEnabled}
        field={field}
        globalFilter={externalGlobalFilter}
        onGlobalFilterChange={onGlobalFilterChange}
        useRegexMode={externalUseRegexMode}
        onUseRegexModeChange={onUseRegexModeChange}
        getRowClassName={
          failedItemKeys?.size
            ? row => {
                const item = row.original as { original?: string };
                const key = `${field}:${item.original?.toLowerCase() || 'unknown'}`;
                return failedItemKeys.has(key) ? 'bg-amber-100 border-l-4 border-l-amber-500' : '';
              }
            : undefined
        }
      />

      {/* Enrich Phase Modal */}
      {modalData && (
        <EnrichPhaseModal
          isOpen={modalOpen}
          onClose={() => {
            setModalOpen(false);
            setModalData(null);
          }}
          originalData={modalData.originalData}
          enrichedData={modalData.enrichedData}
          field={field}
          originalText={modalData.originalText}
        />
      )}
    </div>
  );
};

export default MismatchAnalyzerDataTable;
