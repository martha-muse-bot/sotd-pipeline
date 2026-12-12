/**
 * Shared utility functions for enrich phase change detection
 */

export interface EnrichPhaseChange {
  field: string;
  originalValue: unknown;
  enrichedValue: unknown;
  displayName: string;
}

/** The matched brush's nested knot block, if present. */
const knotOf = (brush: Record<string, unknown> | null | undefined) =>
  brush?.knot as Record<string, unknown> | undefined;

/**
 * Check if there are enrich-phase changes between matched and enriched data
 */
export const hasEnrichPhaseChanges = (
  matchedData: Record<string, unknown> | null,
  enrichedData: Record<string, unknown> | null,
  field: string
): boolean => {
  if (!matchedData || !enrichedData) return false;

  // For brush field, check the enriched data against matched data
  if (field === 'brush') {
    // The enrich phase only adds fiber and knot_size_mm at the top level
    // We need to compare the matched brush structure with the enriched data

    const matchedBrush = matchedData;
    const enrichedBrush = enrichedData;

    // Check fiber changes
    const matchedFiber = knotOf(matchedBrush)?.fiber;
    const enrichedFiber = enrichedBrush?.fiber;

    if (enrichedFiber !== undefined && enrichedFiber !== matchedFiber) {
      return true;
    }

    // Check knot size changes
    const matchedKnotSize = knotOf(matchedBrush)?.knot_size_mm;
    const enrichedKnotSize = enrichedBrush?.knot_size_mm;

    if (enrichedKnotSize !== undefined && enrichedKnotSize !== matchedKnotSize) {
      return true;
    }

    // No changes detected
    return false;
  } else if (field === 'razor') {
    // For razor field, check format changes (enriched format vs matched format)
    const matchedFormat = matchedData?.format;
    const enrichedFormat = enrichedData?.format;

    // Only consider it a change if the enriched format exists and is different
    return enrichedFormat !== undefined && enrichedFormat !== matchedFormat;
  } else {
    // For other fields, check top-level fields
    const fieldsToCheck = ['fiber', 'knot_size_mm', 'handle_maker', 'brand', 'model'];

    return fieldsToCheck.some(fieldName => {
      const original = matchedData[fieldName];
      const enriched = enrichedData[fieldName];
      // Only consider it a change if the enriched value exists and is different
      return enriched !== undefined && enriched !== original;
    });
  }
};

/**
 * Get detailed enrich phase changes for display in modal
 */
export const getEnrichPhaseChanges = (
  matchedData: Record<string, unknown>,
  enrichedData: Record<string, unknown>,
  field: string
): EnrichPhaseChange[] => {
  const changes: EnrichPhaseChange[] = [];

  if (!matchedData || !enrichedData) return changes;

  // For brush field, check the enriched data against matched data
  if (field === 'brush') {
    const matchedBrush = matchedData;
    const enrichedBrush = enrichedData;

    // Check fiber changes
    const matchedFiber = knotOf(matchedBrush)?.fiber;
    const enrichedFiber = enrichedBrush?.fiber;

    if (enrichedFiber !== undefined && enrichedFiber !== matchedFiber) {
      changes.push({
        field: 'fiber',
        originalValue: matchedFiber,
        enrichedValue: enrichedFiber,
        displayName: 'Fiber',
      });
    }

    // Check knot size changes
    const matchedKnotSize = knotOf(matchedBrush)?.knot_size_mm;
    const enrichedKnotSize = enrichedBrush?.knot_size_mm;

    if (enrichedKnotSize !== undefined && enrichedKnotSize !== matchedKnotSize) {
      changes.push({
        field: 'knot_size_mm',
        originalValue: matchedKnotSize,
        enrichedValue: enrichedKnotSize,
        displayName: 'Knot Size (mm)',
      });
    }
  } else if (field === 'razor') {
    // For razor field, check format changes
    const matchedFormat = matchedData?.format;
    const enrichedFormat = enrichedData?.format;

    if (enrichedFormat !== undefined && enrichedFormat !== matchedFormat) {
      changes.push({
        field: 'format',
        originalValue: matchedFormat,
        enrichedValue: enrichedFormat,
        displayName: 'Format',
      });
    }
  } else {
    // For other fields, check top-level fields
    const fieldsToCheck = ['fiber', 'knot_size_mm', 'handle_maker', 'brand', 'model'];

    fieldsToCheck.forEach(fieldName => {
      const original = matchedData[fieldName];
      const enriched = enrichedData[fieldName];

      if (enriched !== undefined && enriched !== original) {
        changes.push({
          field: fieldName,
          originalValue: original,
          enrichedValue: enriched,
          displayName: fieldName.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase()),
        });
      }
    });
  }

  return changes;
};

/**
 * Format enrich phase changes for display
 */
export const formatEnrichPhaseChanges = (
  matchedData: Record<string, unknown>,
  enrichedData: Record<string, unknown>,
  field: string
): string => {
  const changes = getEnrichPhaseChanges(matchedData, enrichedData, field);

  if (changes.length === 0) {
    return 'No changes detected';
  }

  return changes
    .map(change => {
      const displayOriginal = change.originalValue ?? 'None';
      const displayEnriched = change.enrichedValue ?? 'None';
      return `${change.displayName}: ${displayOriginal} → ${displayEnriched}`;
    })
    .join('\n');
};
