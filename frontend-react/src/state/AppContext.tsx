import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react';
import type {
  AgentAnalysis, ClaimPayload, Contribution, PredictResult, Theme, ThynkValidation,
} from '../types';
import { currentRegion } from '../lib/region';
import * as api from '../lib/api';
import { settings } from '../lib/region';
import { buildClaimIntelligence, greeting, ruleAnswer, type ChatContext } from '../lib/ruleEngine';

export type TabId = 'overview' | 'knowledgebase' | 'thynk' | 'interactions' | 'shap';
export type ChatMode = 'INACTIVE' | 'RULE_BASED' | 'LLM';

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant' | 'system';
  text: string;
  kind?: 'summary' | 'agent' | 'thinking';
  notice?: 'rag' | 'fallback' | 'summary-rag';
}

export interface Claim { payload: ClaimPayload; result: PredictResult; contributions: Contribution[] }

interface AppState {
  theme: Theme;
  toggleTheme: () => void;
  region: ReturnType<typeof currentRegion>;
  tab: TabId;
  setTab: (t: TabId) => void;
  claim: Claim | null;
  setClaim: (c: Claim | null) => void;
  chatOpen: boolean;
  setChatOpen: (v: boolean) => void;
  chat: {
    mode: ChatMode;
    messages: ChatMessage[];
    busy: boolean;
    agentPending: boolean;
    thynk: ThynkValidation | null;
    agent: AgentAnalysis | null;
    send: (text: string) => Promise<void>;
  };
}

const Ctx = createContext<AppState | null>(null);

export function applyTheme(theme: Theme) {
  if (theme === 'light') document.documentElement.setAttribute('data-theme', 'light');
  else document.documentElement.removeAttribute('data-theme');
  localStorage.setItem('dp-theme', theme);
}

export function savedTheme(): Theme {
  // Clinical light theme by default; an explicit choice is remembered.
  return localStorage.getItem('dp-theme') === 'dark' ? 'dark' : 'light';
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(savedTheme);
  const [tab, setTab] = useState<TabId>('overview');
  const [claim, setClaimState] = useState<Claim | null>(null);
  const [chatOpen, setChatOpen] = useState(false);

  const [mode, setMode] = useState<ChatMode>('INACTIVE');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [agentPending, setAgentPending] = useState(false);
  const [thynk, setThynk] = useState<ThynkValidation | null>(null);
  const [agent, setAgent] = useState<AgentAnalysis | null>(null);

  const sessionRef = useRef<string | null>(null);
  const modeRef = useRef<ChatMode>('INACTIVE');
  const ctxRef = useRef<ChatContext | null>(null);
  const genRef = useRef(0);       // bumps on every new claim; stale async work checks it
  const idRef = useRef(0);
  const nextId = () => ++idRef.current;

  const toggleTheme = useCallback(() => {
    setTheme(t => {
      const next = t === 'light' ? 'dark' : 'light';
      applyTheme(next); // set before React re-renders so charts read the new tokens
      return next;
    });
  }, []);

  const setModeBoth = (m: ChatMode) => { modeRef.current = m; setMode(m); };

  const pollAgent = useCallback(async (sessionId: string, gen: number, attempt = 0) => {
    if (gen !== genRef.current || attempt >= 10) { if (gen === genRef.current) setAgentPending(false); return; }
    const data = await api.agentAnalysis(sessionId);
    if (gen !== genRef.current) return;
    if (!data) { setAgentPending(false); return; }
    if (data.status === 'pending') {
      setTimeout(() => pollAgent(sessionId, gen, attempt + 1), 5000);
      return;
    }
    setAgentPending(false);
    if (data.status === 'completed') {
      setAgent(data);
      setMessages(ms => [...ms, { id: nextId(), role: 'assistant', text: '', kind: 'agent' }]);
    }
  }, []);

  const startSession = useCallback(async (c: Claim, gen: number) => {
    const ctx: ChatContext = { payload: c.payload, result: c.result, contributions: c.contributions };
    ctxRef.current = ctx;
    const greetId = nextId();
    setMessages([{ id: greetId, role: 'assistant', text: greeting(ctx) }]);
    setModeBoth('RULE_BASED');

    const sr = await api.createSession(buildClaimIntelligence(ctx));
    if (gen !== genRef.current) { if (sr.session_id) api.deleteSession(sr.session_id); return; }
    if (!sr.ok || !sr.session_id) { setModeBoth('RULE_BASED'); return; }

    sessionRef.current = sr.session_id;
    setModeBoth('LLM');
    if (sr.thynk_validation) setThynk(sr.thynk_validation);
    if (settings.useRag()) {
      setAgentPending(true);
      pollAgent(sr.session_id, gen);
    }
    if (sr.initial_summary) {
      const summary = sr.initial_summary;
      setMessages(ms => [
        ...ms.map(m => (m.id === greetId ? { ...m, text: summary, kind: 'summary' as const, notice: sr.rag_used ? ('summary-rag' as const) : undefined } : m)),
        { id: nextId(), role: 'system', text: 'Ask me anything about this claim…' },
      ]);
    }
  }, [pollAgent]);

  const setClaim = useCallback((c: Claim | null) => {
    genRef.current += 1;
    api.deleteSession(sessionRef.current);
    sessionRef.current = null;
    ctxRef.current = null;
    setThynk(null);
    setAgent(null);
    setAgentPending(false);
    setBusy(false);
    setMessages([]);
    setModeBoth('INACTIVE');
    setClaimState(c);
    if (c) startSession(c, genRef.current);
  }, [startSession]);

  const send = useCallback(async (text: string) => {
    const msg = text.trim();
    const ctx = ctxRef.current;
    if (!msg || !ctx) return;
    const gen = genRef.current;
    const thinkingId = nextId();
    setBusy(true);
    setMessages(ms => [...ms, { id: nextId(), role: 'user', text: msg }, { id: thinkingId, role: 'assistant', text: '', kind: 'thinking' }]);

    let reply: ChatMessage;
    if (modeRef.current === 'LLM' && sessionRef.current) {
      const r = await api.chat(sessionRef.current, msg);
      reply = r.ok
        ? { id: thinkingId, role: 'assistant', text: r.answer ?? '', notice: r.rag_used ? 'rag' : undefined }
        : { id: thinkingId, role: 'assistant', text: ruleAnswer(msg, ctx), notice: 'fallback' };
    } else {
      reply = { id: thinkingId, role: 'assistant', text: ruleAnswer(msg, ctx) };
    }
    if (gen !== genRef.current) return;
    setMessages(ms => ms.map(m => (m.id === thinkingId ? reply : m)));
    setBusy(false);
  }, []);

  const value = useMemo<AppState>(() => ({
    theme, toggleTheme, region: currentRegion(), tab, setTab, claim, setClaim, chatOpen, setChatOpen,
    chat: { mode, messages, busy, agentPending, thynk, agent, send },
  }), [theme, toggleTheme, tab, claim, setClaim, chatOpen, mode, messages, busy, agentPending, thynk, agent, send]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp() {
  const v = useContext(Ctx);
  if (!v) throw new Error('useApp outside AppProvider');
  return v;
}
