import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Plotly from 'plotly.js-dist-min';
import type { Figure } from '../lib/charts';
import { useApp } from '../state/AppContext';

const CONFIG = { displayModeBar: false, responsive: false };

/**
 * Renders a Plotly figure at exactly the width of its container. The width is
 * measured with a ResizeObserver, so charts re-fit when the window, the chat
 * drawer or a grid column changes size, and are not drawn while hidden.
 * The container height follows the figure's layout.height, so nothing clips.
 */
export function Plot({ build, deps, className, label, initialHeight = 240 }: {
  build: (width: number) => Figure;
  deps: unknown[];
  className?: string;
  label: string;
  initialHeight?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [height, setHeight] = useState<number>(initialHeight);
  const { theme } = useApp();

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const ro = new ResizeObserver(entries => {
      const w = Math.floor(entries[0].contentRect.width);
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setWidth(prev => (Math.abs(prev - w) >= 2 ? w : prev)));
    });
    ro.observe(el);
    return () => { cancelAnimationFrame(frame); ro.disconnect(); };
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el || width < 40) return;
    const fig = build(width);
    const h = fig.layout.height ?? 300;
    setHeight(h);
    Plotly.react(el, fig.data, { ...fig.layout, width, height: h, autosize: false }, CONFIG);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [width, theme, ...deps]);

  useEffect(() => () => { if (ref.current) Plotly.purge(ref.current); }, []);

  return <div ref={ref} className={`plot ${className ?? ''}`} style={{ height }} role="img" aria-label={label} />;
}
