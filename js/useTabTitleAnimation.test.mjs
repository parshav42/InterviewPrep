import test from 'node:test';
import assert from 'node:assert/strict';

const makeDocument = () => {
  const iconLink = { rel: 'icon', href: '/favicon.ico' };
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

test('useTabTitleAnimation uses the first name in animated titles', async () => {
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
    animation.stop();
  } finally {
    globalThis.document = originalDocument;
    globalThis.window = originalWindow;
  }
});
