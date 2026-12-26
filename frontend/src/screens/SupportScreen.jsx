// screens/SupportScreen.jsx
import { useEffect } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import SEO from '../components/SEO';
import { trackEvent } from '../utils/analytics';
import { KO_FI_URL, canShowSupport } from '../utils/support';
import './SupportScreen.css';

const SupportScreen = () => {
  const { t } = useTranslation();
  const allowed = canShowSupport();

  useEffect(() => {
    if (allowed) trackEvent('support_page_viewed');
  }, [allowed]);

  if (!allowed) return <Navigate to="/" replace />;

  return (
    <main className="screen-container">
      <SEO title={t('support.seo_title')} description={t('support.seo_description')} url="/coffee" />
      <div className="card-large support-card">
        <h1 className="screen-title">{t('support.title')}</h1>
        <p>{t('support.intro')}</p>
        <p>{t('support.tip')}</p>
        <a
          className="btn-primary support-link"
          href={KO_FI_URL}
          target="_blank"
          rel="noopener"
          onClick={() => trackEvent('support_link_clicked')}
        >
          {t('support.button')}
        </a>
        <p className="support-note">{t('support.payment_note')}</p>
        <Link to="/">← {t('common.backToHome')}</Link>
      </div>
    </main>
  );
};

export default SupportScreen;
