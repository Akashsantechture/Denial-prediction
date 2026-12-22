import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { AppProvider, applyTheme, savedTheme } from './state/AppContext';
import './styles/tokens.css';
import './styles/app.css';

applyTheme(savedTheme()); // before the first render, so charts read the right tokens

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppProvider><App /></AppProvider>
  </StrictMode>,
);
