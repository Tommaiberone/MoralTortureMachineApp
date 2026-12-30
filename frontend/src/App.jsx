// App.jsx
import React, { lazy, Suspense } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';

// Import Error Boundary (critical, not lazy loaded)
import ErrorBoundary from './components/ErrorBoundary';
import { AnalyticsConsent } from './components/AnalyticsConsent';

// Lazy load screens for better performance and Core Web Vitals
// Home is loaded immediately as it's the first screen users see
import HomeScreen from './screens/HomeScreen';

// All other screens are lazy loaded to reduce initial bundle size
const EvaluationDilemmasScreen = lazy(() => import('./screens/EvaluationDilemmasScreen'));
const ResultsScreen = lazy(() => import('./screens/ResultsScreen'));
const TutorialScreen = lazy(() => import('./screens/TutorialScreen'));
const AboutScreen = lazy(() => import('./screens/AboutScreen'));
const AnalyticsAdminScreen = lazy(() => import('./screens/AnalyticsAdminScreen'));
const AuthCallbackScreen = lazy(() => import('./screens/AuthCallbackScreen'));
const LegalScreen = lazy(() => import('./screens/LegalScreen'));
const AccountDeleteScreen = lazy(() => import('./screens/AccountDeleteScreen'));
const SeoLandingScreen = lazy(() => import('./screens/SeoLandingScreen'));
const PublicProfileScreen = lazy(() => import('./screens/PublicProfileScreen'));
const ChallengeLandingScreen = lazy(() => import('./screens/ChallengeLandingScreen'));
const ChallengeCompareScreen = lazy(() => import('./screens/ChallengeCompareScreen'));
const PartyRoomHomeScreen = lazy(() => import('./screens/PartyRoomHomeScreen'));
const PartyRoomScreen = lazy(() => import('./screens/PartyRoomScreen'));
const BookChapterEntryScreen = lazy(() => import('./screens/BookChapterEntryScreen'));
const DailyMoralCrimeScreen = lazy(() => import('./screens/DailyMoralCrimeScreen'));
const SupportScreen = lazy(() => import('./screens/SupportScreen'));
const NotFoundScreen = lazy(() => import('./screens/NotFoundScreen'));

import './styles/shared.css';
import './App.css';

// Loading component for lazy-loaded routes
const LoadingScreen = () => (
  <div style={{
    display: 'flex',
    justifyContent: 'center',
    alignItems: 'center',
    height: '100vh',
    fontSize: '1.5rem',
    color: '#fff'
  }}>
    Loading...
  </div>
);

const App = () => {
  return (
    <ErrorBoundary>
      <Router>
        <Suspense fallback={<LoadingScreen />}>
          <Routes>
            {/* Home Screen - Not lazy loaded for instant first paint */}
            <Route path="/" element={<HomeScreen />} />

            {/* All other screens lazy loaded */}
            <Route path="/tutorial" element={<TutorialScreen />} />
            {/* TASK-173: Pass-the-Phone mode was removed; the route redirects
                instead of 404ing because /pass-the-phone is indexed directly
                in sitemap.xml as its own URL, separate from the SEO landings. */}
            <Route path="/pass-the-phone" element={<Navigate to="/evaluation-dilemmas" replace />} />
            <Route path="/evaluation-dilemmas" element={<EvaluationDilemmasScreen />} />
            <Route path="/results" element={<ResultsScreen />} />
            <Route path="/about" element={<AboutScreen />} />
            <Route path="/moral-dilemma-test" element={<SeoLandingScreen landingId="moralDilemmaTest" locale="en" />} />
            <Route path="/it/test-dilemmi-morali" element={<SeoLandingScreen landingId="moralDilemmaTest" locale="it" />} />
            <Route path="/ethical-dilemmas" element={<SeoLandingScreen landingId="ethicalDilemmas" locale="en" />} />
            <Route path="/it/dilemmi-etici" element={<SeoLandingScreen landingId="ethicalDilemmas" locale="it" />} />
            <Route path="/moral-dilemma-game" element={<SeoLandingScreen landingId="moralDilemmaGame" locale="en" />} />
            <Route path="/it/gioco-dilemmi-morali" element={<SeoLandingScreen landingId="moralDilemmaGame" locale="it" />} />
            <Route path="/moral-dilemma-questions" element={<SeoLandingScreen landingId="moralDilemmaQuestions" locale="en" />} />
            <Route path="/it/domande-dilemmi-morali" element={<SeoLandingScreen landingId="moralDilemmaQuestions" locale="it" />} />
            {/* Intentionally unlinked: protected by a server-side admin credential. */}
            <Route path="/admin/analytics" element={<AnalyticsAdminScreen />} />
            <Route path="/auth/callback" element={<AuthCallbackScreen />} />
            <Route path="/privacy" element={<LegalScreen type="privacy" />} />
            <Route path="/cookies" element={<LegalScreen type="cookies" />} />
            <Route path="/terms" element={<LegalScreen type="terms" />} />
            <Route path="/account" element={<AccountDeleteScreen />} />
            <Route path="/delete-account" element={<AccountDeleteScreen />} />
            <Route path="/p/:publicId" element={<PublicProfileScreen />} />
            <Route path="/challenge/:token" element={<ChallengeLandingScreen />} />
            <Route path="/challenge/:token/compare" element={<ChallengeCompareScreen />} />
            <Route path="/party" element={<PartyRoomHomeScreen />} />
            <Route path="/party/:roomCode" element={<PartyRoomScreen />} />
            <Route path="/book/:slug" element={<BookChapterEntryScreen />} />
            <Route path="/daily" element={<DailyMoralCrimeScreen />} />
            <Route path="/coffee" element={<SupportScreen />} />
            <Route path="*" element={<NotFoundScreen />} />
          </Routes>
          <AnalyticsConsent />
        </Suspense>
      </Router>
    </ErrorBoundary>
  );
};

export default App;
