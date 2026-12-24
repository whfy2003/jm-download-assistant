// Choose a template only at page load. Rotation never navigates.
(() => {
  const root = document.documentElement;
  const mobile = document.currentScript.dataset.shell === 'mobile';
  const key = 'jm-display-mode';
  const modes = ['auto','desktop','tablet','mobile'];
  const url = new URL(location.href);
  const routed = url.searchParams.get('_jmShell');
  const explicit = url.searchParams.get('layout');
  let mode = 'auto';
  try { mode = localStorage.getItem(key) || mode; } catch {}
  if (!modes.includes(mode)) mode = 'auto';
  if (!routed && modes.includes(explicit)) mode = explicit;
  if (routed && modes.includes(routed)) {
    mode = routed;
    url.searchParams.delete('_jmShell');
    url.searchParams.delete('layout');
    history.replaceState(history.state, '', url);
  }
  const touch = navigator.maxTouchPoints > 0 || matchMedia('(pointer: coarse)').matches;
  const touchTablet = touch && (/Android|iPad|HarmonyOS/i.test(navigator.userAgent) ||
    navigator.platform === 'MacIntel' || (matchMedia('(pointer: coarse)').matches &&
    !matchMedia('(any-hover: hover)').matches && !/Windows/i.test(navigator.userAgent)));
  const needsMobile = mode === 'auto' ? mobile || touchTablet : mode !== 'desktop';
  if (!routed && mobile !== needsMobile) {
    url.searchParams.set('layout', needsMobile ? 'mobile' : 'desktop');
    url.searchParams.set('_jmShell',mode);
    location.replace(url);
    return;
  }

  const room = matchMedia('(min-width: 720px)');
  function apply() {
    const shortSide = Math.min(screen.width, screen.height);
    const tablet = mode === 'tablet' ? room.matches :
      mode === 'auto' && room.matches && (shortSide >= 600 || (!shortSide && innerHeight >= 600));
    root.dataset.display = mobile ? (tablet ? 'tablet' : 'mobile') : 'desktop';
  }
  apply();
  addEventListener('resize', apply);
  addEventListener('pageshow', apply);
  document.addEventListener('DOMContentLoaded', () => {
    const select = document.getElementById('display-mode');
    select.value = mode;
    select.onchange = () => {
      mode = select.value;
      let remembered = false;
      try { localStorage.setItem(key, mode); remembered = true; } catch {}
      const target = new URL(location.href);
      target.searchParams.delete('layout');
      if (!remembered && mode !== 'auto') target.searchParams.set('layout', mode);
      if ((mobile && ['mobile','tablet'].includes(mode)) || (!mobile && mode === 'desktop')) {
        history.replaceState(history.state, '', target);
        apply();
        return;
      }
      if (remembered && mode !== 'auto') {
        target.searchParams.set('layout',mode === 'desktop' ? 'desktop' : 'mobile');
        target.searchParams.set('_jmShell',mode);
      }
      target.searchParams.set('view','settings');
      location.replace(target);
    };
  });
})();