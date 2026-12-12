import { isGroupedDataItem, type AnalyzerDataItem, type MismatchItem } from '../services/api';

/**
 * Selection key for an analyzer row. Must match the key MismatchAnalyzerDataTable
 * hands to onItemSelection: grouped rows have no `original`, so they key by
 * matched_string.
 */
export function analyzerItemKey(field: string, item: AnalyzerDataItem): string {
  const text = isGroupedDataItem(item) ? item.matched_string : item.original;
  return `${field}:${text?.toLowerCase() || 'unknown'}`;
}

/** True when the selection includes a row not already intentionally unmatched. */
export function selectionAddsUnmatched(
  field: string,
  items: MismatchItem[],
  selectedItems: Set<string>
): boolean {
  return items.some(
    item =>
      selectedItems.has(analyzerItemKey(field, item)) &&
      item.mismatch_type !== 'intentionally_unmatched'
  );
}
