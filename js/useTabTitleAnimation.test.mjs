import test from 'node:test';
import assert from 'node:assert/strict';

const makeDocument = () => {
  const iconLink = { rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg' };
  return {
    title: 'InterviewAI | Practice with purpose',
    hidden: false,
    addEventListener: () => {},
    removeEventListener: () => {},
    head: { appendChild: () => {} },
    querySelector: (selector) => {
      if (selector === 'link[rel*="icon"]') return iconLink;
      return null;
    },
  };
};

test('useTabTitleAnimation restores the original title and clears the interval on focus', async () => {
  const originalDocument = globalThis.document;
  const originalWindow = globalThis.window;

  globalThis.document = makeDocument();
  globalThis.window = {
    matchMedia: () => ({ matches: false }),
    addEventListener: () => {},
    removeEventListener: () => {},
    focus: () => {},
  };

  try {
    const { useTabTitleAnimation } = await import('./useTabTitleAnimation.mjs');
    const cleanup = useTabTitleAnimation();

    cleanup.stop();
    assert.equal(globalThis.document.title, 'InterviewAI | Practice with purpose');
  } finally {
    globalThis.document = originalDocument;
    globalThis.window = originalWindow;
  }
});

test('animated titles use the first name and keep the InterviewAI icon', async () => {
  const originalDocument = globalThis.document;
  const originalWindow = globalThis.window;
  let intervalCallback;

  globalThis.document = makeDocument();
  globalThis.window = {
    matchMedia: () => ({ matches: false }),
    addEventListener: () => {},
    removeEventListener: () => {},
    setInterval: (callback) => {
      intervalCallback = callback;
      return 1;
    },
    clearInterval: () => {},
  };

  try {
    const { useTabTitleAnimation } = await import('./useTabTitleAnimation.mjs');
    const animation = useTabTitleAnimation({
      nameResolver: () => 'Parshav Sharma',
    });

    animation.start();
    intervalCallback();
    assert.equal(globalThis.document.title, 'Hey Parshav 👋');
    assert.equal(globalThis.document.querySelector('link[rel*="icon"]').href, '/favicon.svg');
    animation.stop();
    assert.equal(globalThis.document.querySelector('link[rel*="icon"]').href, '/favicon.svg');
  } finally {
    globalThis.document = originalDocument;
    globalThis.window = originalWindow;
  }
});
