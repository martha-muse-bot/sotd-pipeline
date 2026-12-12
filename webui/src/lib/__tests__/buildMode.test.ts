/**
 * Build-mode flag tests. The public build (vite.config.public.ts) defines
 * __PUBLIC_BUILD__; the admin build and jest do not (setupTests sets it to
 * false explicitly so tests can flip it).
 */
import { isPublicBuild } from '../buildMode';

const publicBuildGlobal = globalThis as typeof globalThis & { __PUBLIC_BUILD__?: boolean };

describe('isPublicBuild', () => {
  const original = publicBuildGlobal.__PUBLIC_BUILD__;

  afterEach(() => {
    publicBuildGlobal.__PUBLIC_BUILD__ = original;
  });

  it('returns false when the flag is false', () => {
    publicBuildGlobal.__PUBLIC_BUILD__ = false;
    expect(isPublicBuild()).toBe(false);
  });

  it('returns true when the flag is true', () => {
    publicBuildGlobal.__PUBLIC_BUILD__ = true;
    expect(isPublicBuild()).toBe(true);
  });

  it('returns false when the flag is undefined (admin/jest default)', () => {
    delete publicBuildGlobal.__PUBLIC_BUILD__;
    expect(isPublicBuild()).toBe(false);
  });
});
