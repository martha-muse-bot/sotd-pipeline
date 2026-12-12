import { analyzerItemKey, selectionAddsUnmatched } from '../analyzerItemKey';
import type { GroupedDataItem, MismatchItem } from '../../services/api';

describe('analyzerItemKey', () => {
  it('keys mismatch rows by lowercased original', () => {
    const item = { original: 'Merkur 34C', matched: {} } as unknown as MismatchItem;
    expect(analyzerItemKey('razor', item)).toBe('razor:merkur 34c');
  });

  it('keys grouped rows by lowercased matched_string (they have no original)', () => {
    const item = {
      matched_string: 'Barrister and Mann - Seville',
      is_grouped: true,
    } as unknown as GroupedDataItem;
    expect(analyzerItemKey('soap', item)).toBe('soap:barrister and mann - seville');
  });

  it("falls back to 'unknown' when the text is missing", () => {
    const item = { matched: {} } as unknown as MismatchItem;
    expect(analyzerItemKey('blade', item)).toBe('blade:unknown');
  });
});

describe('selectionAddsUnmatched', () => {
  const item = (original: string, mismatch_type?: string) =>
    ({ original, matched: {}, mismatch_type }) as unknown as MismatchItem;

  it('is true when a selected row is not yet intentionally unmatched', () => {
    const items = [item('Foo Razor'), item('Bar Razor')];
    expect(selectionAddsUnmatched('razor', items, new Set(['razor:bar razor']))).toBe(true);
  });

  it('is false when every selected row is already intentionally unmatched', () => {
    const items = [item('Foo Razor', 'intentionally_unmatched'), item('Bar Razor')];
    expect(selectionAddsUnmatched('razor', items, new Set(['razor:foo razor']))).toBe(false);
  });

  it('is false when nothing in the list is selected', () => {
    expect(selectionAddsUnmatched('razor', [item('Foo Razor')], new Set())).toBe(false);
  });
});
