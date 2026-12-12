// jest-dom adds custom jest matchers for asserting on DOM nodes.
// allows you to do things like:
// expect(element).toHaveTextContent(/react/i)
// learn more: https://github.com/testing-library/jest-dom
import '@testing-library/jest-dom';
import { TextEncoder, TextDecoder } from 'util';

const publicBuildGlobal = globalThis as typeof globalThis & { __PUBLIC_BUILD__?: boolean };

// Mock browser APIs that are not available in jsdom
global.ResizeObserver = jest.fn().mockImplementation(() => ({
  observe: jest.fn(),
  unobserve: jest.fn(),
  disconnect: jest.fn(),
}));

// Mock scrollIntoView
Element.prototype.scrollIntoView = jest.fn();

// Mock matchMedia
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: jest.fn().mockImplementation(query => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: jest.fn(), // deprecated
    removeListener: jest.fn(), // deprecated
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    dispatchEvent: jest.fn(),
  })),
});

// Mock IntersectionObserver
global.IntersectionObserver = jest.fn().mockImplementation(() => ({
  observe: jest.fn(),
  unobserve: jest.fn(),
  disconnect: jest.fn(),
}));

// Mock getComputedStyle
Object.defineProperty(window, 'getComputedStyle', {
  value: () => ({
    getPropertyValue: () => '',
  }),
});

// Mock TextEncoder/TextDecoder for React Router v7
if (typeof global.TextEncoder === 'undefined') {
  // Node's util classes differ structurally from the DOM lib types; same runtime API
  Object.assign(global, { TextEncoder, TextDecoder });
}

// This file is automatically loaded by Jest before running tests
// Add any global test setup here

// Public-build flag default for tests (vite.config.public.ts sets it to true
// via Vite `define` in real public bundles; tests can flip it per-test).
publicBuildGlobal.__PUBLIC_BUILD__ = false;
