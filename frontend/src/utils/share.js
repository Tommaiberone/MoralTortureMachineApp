import { Share } from '@capacitor/share';

import { trackEvent } from './analytics';
import { isNativePlatform } from './platform';

// TASK-383: the public site every shared link must point to. Inside the
// Android app the page is served from Capacitor's local server, so
// window.location.origin is https://localhost there: a link built from it is
// dead for whoever receives it. On the web the current origin is already the
// right one (and keeps local development links working).
export const PUBLIC_SITE_ORIGIN = 'https://moraltorturemachine.com';

export const getShareOrigin = () => (
  isNativePlatform() ? PUBLIC_SITE_ORIGIN : window.location.origin
);

// Absolute link to a path of the public site, safe to send to someone else.
export const shareUrlFor = (path = '/') => new URL(path, getShareOrigin()).toString();

export const isShareCancelled = (error) => (
  error?.name === 'AbortError' || /cancel/i.test(String(error?.message || ''))
);

export const copyToClipboard = async (text) => {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
};

/**
 * TASK-384: share a message and its link through the best channel this
 * device has. Android uses the native share sheet of @capacitor/share (the
 * WebView implements neither navigator.share nor downloads); the web uses
 * navigator.share where it exists and otherwise copies text and link.
 * Returns the method used: native_share, native_share_cancelled, copy_link
 * or failed.
 */
export const shareMessage = async ({ text, url }) => {
  const fullText = text ? `${text}\n\n${url}` : url;
  try {
    if (isNativePlatform()) {
      await Share.share({ text: fullText });
      return 'native_share';
    }
    if (navigator.share) {
      await navigator.share(text ? { text, url } : { url });
      return 'native_share';
    }
  } catch (error) {
    if (isShareCancelled(error)) return 'native_share_cancelled';
    console.warn('Native share failed, falling back to clipboard:', error);
  }
  return (await copyToClipboard(fullText)) ? 'copy_link' : 'failed';
};

/**
 * TASK-384: a share counts as a share only when it was neither abandoned nor
 * broken. A dismissed share sheet sends share_sheet_dismissed and an error
 * sends share_failed instead of the surface's own "shared" event, so the
 * funnels count real shares rather than taps on the button.
 */
export const trackShareOutcome = (eventName, method, properties = {}) => {
  if (method === 'native_share_cancelled') {
    trackEvent('share_sheet_dismissed', { surface: eventName, ...properties });
    return;
  }
  if (method === 'failed') {
    trackEvent('share_failed', { surface: eventName, ...properties });
    return;
  }
  trackEvent(eventName, { ...properties, method });
};
