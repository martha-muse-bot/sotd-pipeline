import { isGroupedDataItem, type AnalyzerDataItem } from '../services/api';

/**
 * Selection key for a Match Analyzer row. Grouped rows (soap brand/scent groups)
 * have no `original`, so they key by `matched_string`.
 */
export function analyzerItemKey(field: string, item: AnalyzerDataItem): string {
  const text = isGroupedDataItem(item) ? item.matched_string : item.original;
  return `${field}:${text?.toLowerCase() || 'unknown'}`;
}
