import { isNativePlatform } from './platform';

export const KO_FI_URL = 'https://ko-fi.com/tommasobersani';

/**
 * TASK-405: the tip page exists on the website only. Google Play does not let
 * an app send people to a payment outside its own billing, so the packaged
 * app must show neither the page nor a link to it.
 */
export const canShowSupport = () => !isNativePlatform();
