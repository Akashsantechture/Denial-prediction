import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icon';
import { AgentCard } from './AgentCard';
import { Markdown } from '../lib/markdown';
import { useApp } from '../state/AppContext';

export function ChatDrawer() {
  const { chatOpen, setChatOpen, chat, region } = useApp();
  const [input, setInput] = useState('');
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const active = chat.mode !== 'INACTIVE';

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat.messages, chat.agentPending, chatOpen]);

  useEffect(() => { if (chatOpen && active) inputRef.current?.focus(); }, [chatOpen, active]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && chatOpen) setChatOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [chatOpen, setChatOpen]);

  const submit = () => {
    if (!input.trim() || chat.busy || !active) return;
    chat.send(input);
    setInput('');
  };

  return (
    <aside className={`drawer ${chatOpen ? 'open' : ''}`} aria-label="AI Claims Analyst" aria-hidden={!chatOpen}>
      <header className="drawer-head">
        <div className="drawer-title">
          <span className="drawer-avatar"><img src="assets/bot.png" alt="" /></span>
          <div><div>AI Claims Analyst</div><div className={`drawer-status ${active ? 'on' : ''}`}>{active ? (chat.busy ? 'Analysing…' : 'Online · claim loaded') : 'Waiting for a claim'}</div></div>
        </div>
        <button className="icon-btn" onClick={() => setChatOpen(false)} aria-label="Close analyst" tabIndex={chatOpen ? 0 : -1}><Icon name="x" size={16} /></button>
      </header>
      <div className="drawer-sub">
        <span>Powered by Model · Thynk · Knowledge Base</span>
        {chat.mode === 'LLM' && <span className="mode-badge llm" title="AI model · predictions · Thynk validation · knowledge base"><Icon name="sparkles" size={11} /> Full analysis</span>}
        {chat.mode === 'RULE_BASED' && <span className="mode-badge rule" title="AI Analyst unavailable — using the local rule engine"><Icon name="zap" size={11} /> Rule-based</span>}
      </div>

      <div className="drawer-body" ref={listRef} aria-live="polite">
        {!active && (
          <div className="drawer-idle">
            <span className="drawer-idle-icon" aria-hidden="true"><Icon name="message-square" size={24} /></span>
            <strong>Your claims analyst is ready</strong>
            <p>Submit a claim on the Overview tab. The analyst will summarise the denial risk, cite the applicable rules and suggest fixes.</p>
          </div>
        )}
        {chat.messages.map(m => {
          if (m.kind === 'agent') return chat.agent ? <AgentCard key={m.id} data={chat.agent} thynk={chat.thynk} /> : null;
          if (m.role === 'system') return <div key={m.id} className="system-msg">{m.text}</div>;
          if (m.kind === 'thinking') return <div key={m.id} className="bubble assistant thinking"><span className="dots"><i /><i /><i /></span> Thinking…</div>;
          return (
            <div key={m.id} className={`bubble ${m.role} ${m.kind === 'summary' ? 'summary' : ''}`}>
              {m.role === 'user' ? <p>{m.text}</p> : <Markdown text={m.text} />}
              {m.notice === 'summary-rag' && <p className="notice"><Icon name="sparkles" size={12} /> Analysis powered by Model · Thynk · {region.toUpperCase()} knowledge base</p>}
              {m.notice === 'rag' && <p className="notice"><Icon name="sparkles" size={12} /> Response enhanced with the rule knowledge base</p>}
              {m.notice === 'fallback' && <p className="notice warn"><Icon name="zap" size={12} /> Local response — AI Analyst temporarily unavailable.</p>}
            </div>
          );
        })}
        {chat.agentPending && <div className="system-msg"><Icon name="clock" size={12} /> Running deep rule analysis in the background…</div>}
      </div>

      <form className="drawer-input" onSubmit={e => { e.preventDefault(); submit(); }}>
        <input ref={inputRef} value={input} onChange={e => setInput(e.target.value)} disabled={!active || chat.busy}
          placeholder={active ? 'Ask about this claim…' : 'Submit a claim to activate…'} autoComplete="off" aria-label="Message" tabIndex={chatOpen ? 0 : -1} />
        <button type="submit" className="send-btn" disabled={!active || chat.busy || !input.trim()} aria-label="Send" tabIndex={chatOpen ? 0 : -1}><Icon name="send" size={15} /></button>
      </form>
    </aside>
  );
}
