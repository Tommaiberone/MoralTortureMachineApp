import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

import SEO from '../components/SEO';
import PushOptIn from '../components/PushOptIn';
import ChallengeLinkShare from '../components/ChallengeLinkShare';
import usePushOpened from '../hooks/usePushOpened';
import { getAnonymousUserId, getApiHeaders, getAuthenticatedApiHeaders } from '../utils/session';
import { trackEvent } from '../utils/analytics';
import { shareDuelCard } from '../utils/shareCard';
import { withShareAttribution } from '../utils/attribution';
import { shareUrlFor, trackShareOutcome } from '../utils/share';
import { navigateToMode } from '../utils/startMode';
import { AUTH_PROMPT_COPY_VARIANTS, getExperimentVariant } from '../utils/experiments';
import useAuth from '../auth/useAuth';
import './ChallengeCompareScreen.css';

const ChallengeCompareScreen = () => {
  const { token } = useParams();
  const navigate = useNavigate();
  const { t, i18n } = useTranslation();
  const auth = useAuth();
  usePushOpened();
  // TASK-219: same login-prompt copy experiment as ResultsScreen/
  // ChallengeLandingScreen, applied here to the challenge_rematch surface
  // (challenge_compare's optional pair-insight unlock prompt is a different,
  // softer upsell and deliberately excluded from this experiment).
  const authPromptVariant = getExperimentVariant('auth_prompt_copy', AUTH_PROMPT_COPY_VARIANTS, getAnonymousUserId());
  const [comparison, setComparison] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [rematchToken, setRematchToken] = useState('');
  const [creatingRematch, setCreatingRematch] = useState(false);
  const [rematchLoginRequired, setRematchLoginRequired] = useState(false);
  const viewTracked = useRef(false);
  const loginPromptTracked = useRef(false);

  const API_URL = import.meta.env.VITE_API_URL;

  useEffect(() => {
    let cancelled = false;
    const fetchComparison = async () => {
      setLoading(true);
      setError('');
      try {
        const headers = auth.session?.idToken
          ? getAuthenticatedApiHeaders(auth.session.idToken)
          : getApiHeaders();
        const response = await fetch(`${API_URL}/challenges/${token}/compare?language=${i18n.language}`, {
          headers,
        });
        if (response.status === 409) {
          navigate(`/challenge/${token}`, { replace: true });
          return;
        }
        if (!response.ok) throw new Error(`compare failed: ${response.status}`);
        const data = await response.json();
        if (cancelled) return;
        setComparison(data);
        if (!viewTracked.current) {
          viewTracked.current = true;
          trackEvent('challenge_compare_viewed', {
            overall_agreement_pct: data.compatibility.overallAgreementPct,
            challenge_token: token,
            // TASK-385: splits participants from people who were sent the
            // comparison, so the spectator CTA has a denominator.
            is_participant: Boolean(data.isParticipant),
            // TASK-391: how many people finished the link this came from.
            guest_count: data.group?.guestCount ?? 1,
          });
        }
        // TASK-14: the login prompt only fires once we know the pair insight
        // is actually still locked, not on every mount/re-fetch.
        if (!data.pairInsightUnlocked && !loginPromptTracked.current) {
          loginPromptTracked.current = true;
          trackEvent('auth_prompt_shown', { surface: 'challenge_compare', challenge_token: token });
        }
      } catch (fetchError) {
        console.error('Error fetching comparison:', fetchError);
        if (!cancelled) setError(t('challengeCompare.error'));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void fetchComparison();
    return () => { cancelled = true; };
  }, [token, i18n.language, navigate, t, API_URL, auth.session?.idToken]);

  const handleRematch = async () => {
    setCreatingRematch(true);
    setRematchLoginRequired(false);
    try {
      const headers = auth.session?.idToken
        ? getAuthenticatedApiHeaders(auth.session.idToken)
        : getApiHeaders();
      const response = await fetch(`${API_URL}/challenges/${token}/rematch`, {
        method: 'POST',
        headers,
      });
      if (response.status === 401) {
        // TASK-136: a rematch is a repeat Duel interaction, so it requires
        // an account, except for a guest's first link of their own (TASK-403).
        trackEvent('auth_prompt_shown', { surface: 'challenge_rematch', challenge_token: token, variant: authPromptVariant });
        setRematchLoginRequired(true);
        return;
      }
      if (!response.ok) throw new Error(`rematch failed: ${response.status}`);
      const data = await response.json();
      trackEvent('challenge_rematch_clicked', { challenge_token: token });
      // TASK-403: "guests who made their own link" counts this event; without
      // it every link made from here was invisible.
      trackEvent('challenge_share_ready', { object_type: 'rematch' });
      setRematchToken(data.challengeToken);
    } catch (rematchError) {
      console.error('Error creating rematch:', rematchError);
    } finally {
      setCreatingRematch(false);
    }
  };

  if (loading) {
    return <main className="compare-screen"><div className="spinner" /><p>{t('challengeCompare.loading')}</p></main>;
  }

  if (error || !comparison) {
    return (
      <main className="compare-screen">
        <p>{error || t('challengeCompare.error')}</p>
        <a href="/">← {t('common.backToHome')}</a>
      </main>
    );
  }

  const { creator, invitee, compatibility } = comparison;
  const rematchUrl = rematchToken ? shareUrlFor(`/challenge/${rematchToken}`) : '';
  // TASK-391: the creator's link works for everyone, so sending it on needs
  // neither a new challenge nor an account. Set only for the creator.
  const groupUrl = comparison.shareToken ? shareUrlFor(`/challenge/${comparison.shareToken}`) : '';
  const group = comparison.isParticipant ? comparison.group : null;

  const handleSpectatorCta = () => {
    trackEvent('compare_spectator_cta_clicked', { destination: comparison.canJoin ? 'duel' : 'evaluation' });
    if (comparison.canJoin) {
      navigate(`/challenge/${token}`);
      return;
    }
    navigateToMode(navigate, 'evaluation', '/evaluation-dilemmas');
  };

  return (
    <main className="compare-screen">
      <SEO title="Moral Duel Comparison" description={t('challengeCompare.seo_description')} url={`/challenge/${token}/compare`} noindex />
      <h1 className="compare-title">{t('challengeCompare.title')}</h1>
      <p className="compare-overall">{t('challengeCompare.overall', { pct: compatibility.overallAgreementPct })}</p>

      <div className="compare-archetypes">
        <div className="compare-archetype-card" style={{ borderColor: creator.archetype.visual?.color }}>
          <p className="compare-archetype-emoji">{creator.archetype.visual?.emoji}</p>
          <p className="compare-archetype-name">{creator.archetype.name}</p>
        </div>
        <div className="compare-vs">{t('challengeCompare.vs')}</div>
        <div className="compare-archetype-card" style={{ borderColor: invitee.archetype.visual?.color }}>
          <p className="compare-archetype-emoji">{invitee.archetype.visual?.emoji}</p>
          <p className="compare-archetype-name">{invitee.archetype.name}</p>
        </div>
      </div>

      {group && (
        <section className="compare-group">
          <h2 className="compare-next-title">{t('challengeCompare.group_title')}</h2>
          {group.guests ? (
            <>
              <p className="compare-next-text">{t('challengeCompare.group_creator_text', { total: group.guestCount })}</p>
              <ol className="compare-dimension-list compare-group-list">
                {group.guests.map((guest) => (
                  <li
                    className={`compare-dimension-row${guest.isCurrent ? ' is-current' : ''}`}
                    key={guest.challengeToken}
                    aria-current={guest.isCurrent ? 'true' : undefined}
                  >
                    <Link to={`/challenge/${guest.challengeToken}/compare`}>
                      {guest.archetype.visual?.emoji} {guest.archetype.name}
                    </Link>
                    <span className="compare-dimension-agreement">{guest.overallAgreementPct}%</span>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className="compare-next-text">
              {group.rank
                ? t('challengeCompare.group_rank', { rank: group.rank, total: group.guestCount })
                : t('challengeCompare.group_total', { total: group.guestCount })}
            </p>
          )}
        </section>
      )}

      {/* TASK-385: the moment the result lands is when sending it on is most
          tempting, so the next step sits right under the verdict instead of
          below every other block (4 of 80 viewers ever reached it there). */}
      {comparison.isParticipant ? (
        <section className="compare-next">
          <h2 className="compare-next-title">{t('challengeCompare.next_title')}</h2>
          <p className="compare-next-text">
            {t(groupUrl ? 'challengeCompare.next_intro_same_link' : 'challengeCompare.next_intro')}
          </p>
          {groupUrl ? (
            <ChallengeLinkShare
              url={groupUrl}
              shareText={t('challengeCompare.next_share_text')}
              campaign="duel_challenge"
              objectType="challenge"
            />
          ) : rematchLoginRequired ? (
            <div className="compare-login-cta">
              <p className="compare-login-cta-text">{t(`challengeCompare.rematch_login_required_text_${authPromptVariant}`)}</p>
              <button
                type="button"
                className="compare-login-cta-button"
                onClick={() => {
                  trackEvent('auth_prompt_clicked', { surface: 'challenge_rematch', challenge_token: token, variant: authPromptVariant });
                  void auth.login(window.location.pathname);
                }}
              >
                {t('challengeCompare.rematch_login_required_button')}
              </button>
            </div>
          ) : !rematchToken ? (
            <button type="button" className="btn-primary" onClick={handleRematch} disabled={creatingRematch}>
              {creatingRematch ? t('challengeCompare.rematch_creating') : t('challengeCompare.rematch_button')}
            </button>
          ) : (
            <ChallengeLinkShare
              url={rematchUrl}
              shareText={t('challengeCompare.next_share_text')}
              campaign="duel_rematch"
              objectType="rematch"
            />
          )}
          <PushOptIn topic="duel" surface="challenge_compare" context="compare" />
        </section>
      ) : (
        <section className="compare-next">
          <h2 className="compare-next-title">{t('challengeCompare.spectator_title')}</h2>
          <p className="compare-next-text">
            {t(comparison.canJoin ? 'challengeCompare.spectator_join_text' : 'challengeCompare.spectator_text')}
          </p>
          <button
            type="button"
            className="btn-primary"
            onClick={handleSpectatorCta}
          >
            {t(comparison.canJoin ? 'challengeCompare.spectator_join_button' : 'challengeCompare.spectator_button')}
          </button>
        </section>
      )}

      <div className="compare-dimensions">
        <p className="compare-dimension-highlight">
          {t('challengeCompare.most_aligned', { dimension: compatibility.mostAlignedDimension })}
        </p>
        <p className="compare-dimension-highlight">
          {t('challengeCompare.most_divergent', { dimension: compatibility.mostDivergentDimension })}
        </p>
        <div className="compare-dimension-list">
          {Object.entries(compatibility.perDimension).map(([dimension, values]) => (
            <div className="compare-dimension-row" key={dimension}>
              <span className="compare-dimension-name">{dimension}</span>
              <span className="compare-dimension-agreement">{values.agreementPct}%</span>
            </div>
          ))}
        </div>
      </div>

      {comparison.pairInsightUnlocked ? (
        <div className="compare-insight">
          <p className="compare-insight-label">{t('challengeCompare.insight_label')}</p>
          <p className="compare-insight-text">{comparison.pairInsight}</p>
        </div>
      ) : (
        <div className="compare-login-cta">
          <p className="compare-login-cta-text">{t('challengeCompare.login_cta_text')}</p>
          <button
            type="button"
            className="compare-login-cta-button"
            onClick={() => {
              trackEvent('auth_prompt_clicked', { surface: 'challenge_compare', challenge_token: token });
              void auth.login(window.location.pathname);
            }}
          >
            {t('challengeCompare.login_cta_button')}
          </button>
        </div>
      )}

      <div className="compare-card-share">
        <button
          type="button"
          className="compare-card-download-button"
          onClick={async () => {
            const taggedUrl = withShareAttribution(shareUrlFor('/'), { source: 'share_card', campaign: 'duel_compare' });
            const shareText = `${t('challengeCompare.share_card_text')}\n\n${taggedUrl}`;
            const method = await shareDuelCard(comparison, shareText);
            trackShareOutcome('share_card_downloaded', method, { format: 'duel' });
          }}
        >
          {t('challengeCompare.download_card')}
        </button>
      </div>

      <a className="compare-home-link" href="/">← {t('common.backToHome')}</a>
    </main>
  );
};

export default ChallengeCompareScreen;
