// Append to the separately hosted sample dashboard's app/demo-shim.js.
(() => {
  if (window.parent === window) return;

  // The iframe owns its scrollbars; parent CSS cannot style them.
  const styles = document.createElement('style');
  styles.textContent = `
    *, *::before, *::after { scrollbar-width: none !important; }
    *::-webkit-scrollbar { display: none !important; }
    [class*="rounded"] { border-radius: 4px !important; }
  `;
  document.head.append(styles);
  let parentOrigin;
  let touchY;

  window.addEventListener('message', event => {
    if (event.source === window.parent && event.origin !== 'null' && event.data?.type === 'somnia-demo-scroll-init') {
      parentOrigin = event.origin;
    }
  });

  function forward(event, deltaY) {
    if (!parentOrigin || !event.cancelable || !deltaY) return;
    event.preventDefault();
    window.parent.postMessage({ type: 'somnia-demo-scroll', deltaY }, parentOrigin);
  }

  window.addEventListener('wheel', event => {
    if (event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
    const scale = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? innerHeight : 1;
    forward(event, event.deltaY * scale);
  }, { capture: true, passive: false });

  window.addEventListener('touchstart', event => {
    touchY = event.touches.length === 1 ? event.touches[0].clientY : undefined;
  }, { capture: true, passive: true });
  window.addEventListener('touchmove', event => {
    if (touchY === undefined || event.touches.length !== 1) return;
    const y = event.touches[0].clientY;
    forward(event, touchY - y);
    touchY = y;
  }, { capture: true, passive: false });
})();
