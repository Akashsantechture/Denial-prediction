// Small, safe Markdown renderer for analyst messages: builds React nodes,
// never HTML strings. Supports **bold**, *italic*, `code`, bullet and
// numbered lists, "#" headings, a line that is only **bold**, and paragraphs.
import { Fragment, type ReactNode } from 'react';

function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*(.+?)\*\*)|(`([^`]+)`)|(\*([^*\s][^*]*?)\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = `${keyBase}-${i++}`;
    if (m[2] !== undefined) out.push(<strong key={k}>{inline(m[2], k)}</strong>);
    else if (m[4] !== undefined) out.push(<code key={k}>{m[4]}</code>);
    else if (m[6] !== undefined) out.push(<em key={k}>{m[6]}</em>);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text }: { text: string }) {
  const lines = String(text ?? '').replace(/\r\n?/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let para: string[] = [];
  let list: { type: 'ul' | 'ol'; items: string[] } | null = null;

  const flushPara = () => {
    if (!para.length) return;
    const k = `p${blocks.length}`;
    blocks.push(
      <p key={k}>{para.map((l, i) => <Fragment key={i}>{i > 0 && <br />}{inline(l, `${k}-${i}`)}</Fragment>)}</p>,
    );
    para = [];
  };
  const closeList = () => {
    if (!list) return;
    const k = `l${blocks.length}`;
    const items = list.items.map((it, i) => <li key={i}>{inline(it, `${k}-${i}`)}</li>);
    blocks.push(list.type === 'ul' ? <ul key={k} className="md-list">{items}</ul> : <ol key={k} className="md-list">{items}</ol>);
    list = null;
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) { flushPara(); closeList(); continue; }
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (bullet || numbered) {
      flushPara();
      const type = bullet ? 'ul' : 'ol';
      if (!list || list.type !== type) { closeList(); list = { type, items: [] }; }
      list.items.push((bullet || numbered)![1]);
      continue;
    }
    closeList();
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading || /^\*\*[^*]+\*\*:?$/.test(line)) {
      flushPara();
      const title = heading ? heading[1].replace(/\*\*/g, '') : line.replace(/\*\*/g, '').replace(/:$/, '');
      blocks.push(<p key={`h${blocks.length}`} className="md-heading"><strong>{inline(title, `h${blocks.length}`)}</strong></p>);
      continue;
    }
    para.push(line);
  }
  flushPara();
  closeList();
  return <div className="md">{blocks}</div>;
}
