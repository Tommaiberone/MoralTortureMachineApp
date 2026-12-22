import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { trackEvent } from '../utils/analytics';
import { withShareAttribution } from '../utils/attribution';
import { isNativePlatform } from '../utils/platform';
import { copyToClipboard, shareMessage } from '../utils/share';
import './ChallengeLinkShare.css';

const canUseNativeShare = () => isNativePlatform() || Boolean(navigator.share);

/**
 * TASK-385: the one place a Duel link (a new challenge, or a challenge sent
 * on from a finished comparison) is handed to the player to send. Replaces
 * three copies of "link field + WhatsApp + copy link" that had drifted apart
 * in ResultsScreen, ChallengeLandingScreen and ChallengeCompareScreen.
 *
 * The device's own share sheet comes first where there is one (every app
 * the person uses, not only WhatsApp); WhatsApp and copy link stay as the
 * fallback and for desktop. Every outbound link is tagged per channel
 * (TASK-33) so arrivals can be attributed. `share_clicked` fires only for a
 * share that was not abandoned (TASK-384).
 *
 * TASK-400: the Party Room lobby sends its invite from here too, with its own
 * words (`labels`, a locale section with url_label and send_button) and its
 * own `eventName`: a room invite counted as `share_clicked` would inflate the
 * Duel funnel.
 */
const ChallengeLinkShare = ({
  url, shareText, campaign, objectType, variant, eventName = 'share_clicked', labels = 'linkShare',
}) => {
  const { t } = useTranslation();
  const [status, setStatus] = useState('');
  const trackingProps = { object_type: objectType, ...(variant ? { variant } : {}) };
  const tagged = (source) => withShareAttribution(url, { source, campaign, content: variant });

  const handleNativeShare = async () => {
    setStatus('');
    const method = await shareMessage({ text: shareText, url: tagged('native_share') });
    if (method === 'native_share_cancelled') {
      trackEvent('share_sheet_dismissed', { surface: eventName, ...trackingProps });
      return;
    }
    if (method === 'failed') {
      trackEvent('share_failed', { surface: eventName, ...trackingProps });
      return;
    }
    trackEvent(eventName,{ channel: method, ...trackingProps });
    if (method === 'copy_link') setStatus(t('linkShare.copied'));
  };

  const handleWhatsApp = () => {
    trackEvent(eventName,{ channel: 'whatsapp', ...trackingProps });
    const message = `${shareText}\n\n${tagged('whatsapp')}`;
    window.open(`https://api.whatsapp.com/send?text=${encodeURIComponent(message)}`);
  };

  const handleCopy = async () => {
    const copied = await copyToClipboard(`${shareText}\n\n${tagged('copy_link')}`);
    if (!copied) return;
    trackEvent(eventName,{ channel: 'copy_link', ...trackingProps });
    setStatus(t('linkShare.copied'));
  };

  return (
    <div className="link-share">
      <input
        className="link-share-url"
        type="text"
        readOnly
        value={url}
        aria-label={t(`${labels}.url_label`)}
        onFocus={(event) => event.target.select()}
      />
      {canUseNativeShare() && (
        <button type="button" className="btn-primary link-share-primary" onClick={handleNativeShare}>
          {t(`${labels}.send_button`)}
        </button>
      )}
      <div className="link-share-buttons">
        <button type="button" className="link-share-button whatsapp" onClick={handleWhatsApp}>
          {t('linkShare.whatsapp')}
        </button>
        <button type="button" className="link-share-button" onClick={handleCopy}>
          {t('linkShare.copy_link')}
        </button>
      </div>
      {status && <p className="link-share-status" role="status">{status}</p>}
    </div>
  );
};

export default ChallengeLinkShare;
