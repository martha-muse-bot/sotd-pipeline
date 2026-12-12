import { analyzerItemKey } from '../analyzerItemKey';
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
