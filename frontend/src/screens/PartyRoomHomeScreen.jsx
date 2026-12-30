// screens/PartyRoomHomeScreen.jsx
import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

import { getAnonymousUserId, getApiHeaders } from '../utils/session';
import { trackEvent } from '../utils/analytics';
import { getExperimentVariant } from '../utils/experiments';
import './PartyRoomHomeScreen.css';

const API_URL = import.meta.env.VITE_API_URL;

// TASK-222: only the create-room button label is tested, everything else on
// this screen (title, subtitle, tabs, form) stays the same for both arms.
const PARTY_CREATE_COPY_VARIANTS = ['baseline', 'dramatic'];

// TASK-401: same rules as PARTY_ROOM_CODE_ALPHABET/_LENGTH in
// backend_fastapi.py. Codes never contain 0, O, 1, I or L.
const ROOM_CODE_LENGTH = 6;
const IMPOSSIBLE_CODE_CHARACTER = /[^ABCDEFGHJKMNPQRSTUVWXYZ23456789]/;

const PartyRoomHomeScreen = () => {
  const navigate = useNavigate();
  const { t, i18n } = useTranslation();
  const [searchParams] = useSearchParams();
  // TASK-291: a printed gamebook QR's "Convene Tribunal" lands here via
  // BookChapterEntryScreen's redirect to /party?chapterSlug=... - forcing
  // create-only (a chapter room is always freshly created, never joined by
  // code) and passing the slug straight through to POST /party-rooms.
  const chapterSlug = searchParams.get('chapterSlug');
  const [mode, setMode] = useState('create');
  const [displayName, setDisplayName] = useState('');
  const [joinCode, setJoinCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [codeRejection, setCodeRejection] = useState('');
  const partyCreateCopyVariant = getExperimentVariant('party_create_copy', PARTY_CREATE_COPY_VARIANTS, getAnonymousUserId());
  const viewTracked = useRef(false);

  useEffect(() => {
    if (viewTracked.current) return;
    viewTracked.current = true;
    trackEvent('party_home_viewed', { variant: partyCreateCopyVariant, chapter_slug: chapterSlug || undefined });
  }, [partyCreateCopyVariant, chapterSlug]);

  const handleCreate = async (event) => {
    event.preventDefault();
    if (!displayName.trim()) return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`${API_URL}/party-rooms`, {
        method: 'POST',
        headers: getApiHeaders(),
        body: JSON.stringify({
          displayName: displayName.trim(),
          language: i18n.language,
          ...(chapterSlug ? { chapterSlug } : {}),
        }),
      });
      if (!response.ok) throw new Error(`create failed: ${response.status}`);
      const data = await response.json();
      trackEvent('party_room_create_clicked', { variant: partyCreateCopyVariant, chapter_slug: chapterSlug || undefined });
      navigate(`/party/${data.roomCode}`);
    } catch (fetchError) {
      console.error('Error creating party room:', fetchError);
      setError(t('party.createError'));
    } finally {
      setBusy(false);
    }
  };

  const hasImpossibleCharacter = IMPOSSIBLE_CODE_CHARACTER.test(joinCode);
  const codeError = hasImpossibleCharacter ? t('party.codeImpossibleCharacter') : codeRejection;

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setError('');
    setCodeRejection('');
  };

  // TASK-401: the code is checked here, so a wrong one is corrected in place
  // instead of leading to a page with only an error on it.
  const handleJoin = async (event) => {
    event.preventDefault();
    if (busy || !joinCode) return;
    if (hasImpossibleCharacter || joinCode.length !== ROOM_CODE_LENGTH) {
      if (!hasImpossibleCharacter) setCodeRejection(t('party.codeTooShort'));
      trackEvent('party_code_rejected', { reason: hasImpossibleCharacter ? 'impossible_character' : 'too_short' });
      return;
    }
    setBusy(true);
    setError('');
    setCodeRejection('');
    try {
      const response = await fetch(`${API_URL}/party-rooms/${joinCode}?language=${i18n.language}`, {
        headers: getApiHeaders(),
      });
      if (response.status === 404 || response.status === 410) {
        const expired = response.status === 410;
        setCodeRejection(t(expired ? 'party.codeExpired' : 'party.codeNotFound'));
        trackEvent('party_code_rejected', { reason: expired ? 'expired' : 'not_found' });
        return;
      }
      if (!response.ok) throw new Error(`room check failed: ${response.status}`);
      navigate(`/party/${joinCode}`);
    } catch (fetchError) {
      console.error('Error checking party room code:', fetchError);
      setError(t('party.joinError'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="screen-container party-home-screen">
      <h1 className="screen-title-large">{t('party.homeTitle')}</h1>
      <p className="screen-subtitle">{chapterSlug ? t('party.chapterSubtitle') : t('party.homeSubtitle')}</p>

      {!chapterSlug && (
        <div className="party-home-tabs">
          <button
            type="button"
            className={`party-home-tab ${mode === 'create' ? 'active' : ''}`}
            onClick={() => switchMode('create')}
          >
            {t('party.createTab')}
          </button>
          <button
            type="button"
            className={`party-home-tab ${mode === 'join' ? 'active' : ''}`}
            onClick={() => switchMode('join')}
          >
            {t('party.joinTab')}
          </button>
        </div>
      )}

      {mode === 'create' ? (
        <form className="party-home-form" onSubmit={handleCreate}>
          <label htmlFor="party-create-name">{t('party.yourNameLabel')}</label>
          <input
            id="party-create-name"
            type="text"
            maxLength={40}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder={t('party.yourNamePlaceholder')}
            required
          />
          <button type="submit" className="btn-primary" disabled={busy}>
            {busy ? t('party.creating') : t(`party.createButton_${partyCreateCopyVariant}`)}
          </button>
        </form>
      ) : (
        <form className="party-home-form" onSubmit={handleJoin}>
          <label htmlFor="party-join-name">{t('party.roomCodeLabel')}</label>
          <input
            id="party-join-name"
            type="text"
            maxLength={ROOM_CODE_LENGTH}
            value={joinCode}
            onChange={(event) => {
              setJoinCode(event.target.value.replace(/\s/g, '').toUpperCase());
              setCodeRejection('');
            }}
            placeholder={t('party.roomCodePlaceholder')}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            aria-invalid={Boolean(codeError)}
            aria-describedby={codeError ? 'party-code-error' : undefined}
            required
          />
          {codeError && <p id="party-code-error" role="alert" className="party-home-error">{codeError}</p>}
          <button type="submit" className="btn-primary" disabled={busy}>
            {busy ? t('party.joining') : t('party.joinButton')}
          </button>
          {codeRejection && (
            <button type="button" className="btn-secondary" onClick={() => switchMode('create')}>
              {t('party.createInsteadButton')}
            </button>
          )}
        </form>
      )}

      {error && <p role="alert" className="party-home-error">{error}</p>}

      <p><a href="/">← {t('common.backToHome')}</a></p>
    </main>
  );
};

export default PartyRoomHomeScreen;
