/**
 * Mobile Native Features
 * Gestisce funzionalità native come haptic feedback, share, etc.
 */

import { Haptics, ImpactStyle } from '@capacitor/haptics';
import { Browser } from '@capacitor/browser';
import { isNativePlatform } from './platform';

/**
 * Vibrazione leggera (tap su bottone)
 */
export const hapticLight = async () => {
  if (isNativePlatform()) {
    try {
      await Haptics.impact({ style: ImpactStyle.Light });
    } catch (e) {
      console.warn('Haptics not available:', e);
    }
  }
};

/**
 * Vibrazione media (selezione)
 */
export const hapticMedium = async () => {
  if (isNativePlatform()) {
    try {
      await Haptics.impact({ style: ImpactStyle.Medium });
    } catch (e) {
      console.warn('Haptics not available:', e);
    }
  }
};

/**
 * Vibrazione forte (azione importante)
 */
export const hapticHeavy = async () => {
  if (isNativePlatform()) {
    try {
      await Haptics.impact({ style: ImpactStyle.Heavy });
    } catch (e) {
      console.warn('Haptics not available:', e);
    }
  }
};

/**
 * Vibrazione di notifica (successo/errore)
 */
export const hapticNotification = async (type = 'SUCCESS') => {
  if (isNativePlatform()) {
    try {
      await Haptics.notification({ type });
    } catch (e) {
      console.warn('Haptics not available:', e);
    }
  }
};

/**
 * Apri URL in browser nativo (in-app browser)
 */
export const openInBrowser = async (url) => {
  if (isNativePlatform()) {
    try {
      await Browser.open({ 
        url,
        presentationStyle: 'popover',
        toolbarColor: '#1a1a1a',
      });
    } catch (e) {
      console.error('Browser open failed:', e);
      // Fallback
      window.open(url, '_blank');
    }
  } else {
    window.open(url, '_blank');
  }
};

/**
 * Chiudi browser in-app
 */
export const closeBrowser = async () => {
  if (isNativePlatform()) {
    try {
      await Browser.close();
    } catch (e) {
      console.warn('Browser close failed:', e);
    }
  }
};
