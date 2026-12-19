'use client';

import * as React from 'react';
import { useTheme } from 'next-themes';
import { mermaidSvgHostDocument } from '@/components/mermaid-svg-host';

function newChannelToken(): string {
  return [...crypto.getRandomValues(new Uint8Array(16))].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** Rendering runs in a disposable opaque-origin document; chart CSS never enters this page. */
export function MermaidDiagram({ chart }: { chart: string }) {
  const { resolvedTheme } = useTheme();
  const theme = resolvedTheme === 'dark' ? 'dark' : 'default';
  return (
    <div className="not-prose relative my-3 overflow-x-auto rounded-md border border-border bg-background p-3">
      {chart.trim()
        ? <MermaidRenderer key={`${theme}:${chart}`} chart={chart} theme={theme} />
        : <p className="text-sm text-muted-foreground">Mermaid bloğu boş.</p>}
    </div>
  );
}

function MermaidRenderer({ chart, theme }: { chart: string; theme: 'dark' | 'default' }) {
  const frame = React.useRef<HTMLIFrameElement>(null);
  const [channel, setChannel] = React.useState<string | null>(null);
  const [svg, setSvg] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    const token = newChannelToken();
    let timeout: ReturnType<typeof setTimeout>;
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      clearTimeout(timeout);
      window.removeEventListener('message', receive);
      setChannel(null); // Release the heavy renderer immediately after each result.
    };
    const receive = (event: MessageEvent) => {
      // Accept token-matched messages from the renderer frame. Prefer source
      // matching when the ref is ready; ignore other frames with the same token.
      if (!event.data || event.data.token !== token) return;
      if (frame.current?.contentWindow && event.source !== frame.current.contentWindow) return;
      if (event.data.type === 'mermaid:ready') {
        frame.current?.contentWindow?.postMessage({ type: 'mermaid:render', token, chart, theme }, '*');
      } else if (event.data.type === 'mermaid:result') {
        const rendered = event.data.svg;
        if (typeof rendered !== 'string' || rendered.length > 10 * 1024 * 1024 || !/^<svg[\s>]/i.test(rendered.trim())) {
          setError('Geçersiz diyagram çıktısı.'); setSvg(null);
        } else { setSvg(rendered); setError(null); }
        finish();
      } else if (event.data.type === 'mermaid:error') {
        setError(typeof event.data.message === 'string' ? event.data.message.slice(0, 400) : 'Diyagram çizilemedi.');
        setSvg(null); finish();
      }
    };
    window.addEventListener('message', receive);
    const debounce = setTimeout(() => {
      setChannel(token);
      timeout = setTimeout(() => { setError('Diyagram çizimi zaman aşımına uğradı.'); setSvg(null); finish(); }, 30000);
    }, 300);
    return () => { finished = true; clearTimeout(debounce); clearTimeout(timeout); window.removeEventListener('message', receive); };
  }, [chart, theme]);

  return (
    <>
      {channel && <iframe key={channel} ref={frame} src={'/mermaid-renderer#' + channel} sandbox="allow-scripts" referrerPolicy="no-referrer" title="Yalıtılmış diyagram çizicisi" aria-hidden tabIndex={-1} className="pointer-events-none absolute h-px w-px border-0 opacity-0" />}
      {error ? <p role="status" className="text-sm text-destructive">Mermaid diyagramı çizilemedi. {error}</p>
          : svg ? <MermaidSvgDisplay svg={svg} />
            : <div className="h-24 animate-pulse rounded-md bg-muted" aria-hidden />}
    </>
  );
}

/** Displays Mermaid SVG in a scriptless frame so foreignObject labels paint. */
function MermaidSvgDisplay({ svg }: { svg: string }) {
  const frame = React.useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = React.useState(160);

  const host = React.useMemo(() => {
    try {
      // srcDoc stays same-origin under allow-same-origin and avoids blob: frame-src CSP gaps.
      return mermaidSvgHostDocument(svg);
    } catch {
      return null;
    }
  }, [svg]);

  React.useEffect(() => {
    const node = frame.current;
    if (!node || !host) return;

    const onLoad = () => {
      try {
        const root = node.contentDocument?.querySelector('svg') ?? node.contentDocument?.body;
        const measured = root ? Math.ceil(root.getBoundingClientRect().height) : 0;
        if (measured > 0) setHeight(measured);
      } catch {
        // Measurement is best-effort; the diagram still paints inside the frame.
      }
    };

    node.addEventListener('load', onLoad);
    // srcDoc may already be loaded when the effect runs after first paint.
    if (node.contentDocument?.readyState === 'complete') onLoad();
    return () => node.removeEventListener('load', onLoad);
  }, [host]);

  if (!host) {
    return <p role="status" className="text-sm text-destructive">Mermaid diyagramı çizilemedi. Geçersiz diyagram çıktısı.</p>;
  }

  return (
    <iframe
      ref={frame}
      srcDoc={host}
      // Scripts stay off; same-origin lets us measure SVG height after paint.
      sandbox="allow-same-origin"
      title="Mermaid diyagramı"
      role="img"
      aria-label="Mermaid diyagramı"
      data-mermaid-rendered="true"
      className="w-full border-0 bg-transparent"
      style={{ height }}
    />
  );
}
