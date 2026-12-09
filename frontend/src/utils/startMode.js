// Starting a game mode shows its tutorial the first time and goes straight
// to the mode afterwards. Shared by every entry point that starts a mode
// (home, SEO landings, the Duel comparison's spectator CTA) so they cannot
// drift apart.
export const navigateToMode = (navigate, mode, route) => {
  if (localStorage.getItem(`tutorial_completed_${mode}`) === 'true') {
    navigate(route);
    return;
  }
  navigate('/tutorial', { state: { mode } });
};
